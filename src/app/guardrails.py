"""Input check, output guard and turn-cap escalation.

- validate:  trust boundary (CR-7); builds the chat state
- guard:     no invented facts (ADR-002)
- escalate:  turn cap reached, stop and ask the user (ADR-009)"""
import json
import re
import time
import uuid

from common import InvalidInput, emit, load_prompt, now_iso, seconds_left
from faults import CHAT_FAULTS, TOOL_FAULTS, accept_faults, maybe_fail
from store import block_task

# ---------------- validate ----------------
REQUEST_BUDGET_MS = 22_000
USER_ID_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")


def validate_user_id(value) -> str:
    user_id = str(value or "").strip()
    if not USER_ID_RE.match(user_id):
        raise InvalidInput("user_id must be 1-64 characters: letters, digits, _ . @ -")
    return user_id


def validate(state: dict, deps) -> dict:
    user_id = validate_user_id(state.get("user_id"))
    message = str(state.get("message") or "").strip()
    if not message:
        raise InvalidInput("message is required")
    if len(message) > deps.settings.max_message_chars:
        raise InvalidInput(f"message must be at most {deps.settings.max_message_chars} characters")

    faults = accept_faults(state, deps, CHAT_FAULTS | TOOL_FAULTS)

    # A request may LOWER its own planning-turn cap (1..MAX_TURNS), never raise it.
    max_turns = deps.settings.max_turns
    requested = state.get("max_turns")
    if isinstance(requested, int) and not isinstance(requested, bool) and 1 <= requested < max_turns:
        max_turns = requested

    return {
        "request_id": str(uuid.uuid4()),
        "user_id": user_id,
        "message": message,
        "received_at": now_iso(),
        # The API waits 30 s and the Lambda stops at 29 s; the work budget is 22 s so a reply always fits.
        "deadline_ms": int(time.time() * 1000) + REQUEST_BUDGET_MS,
        "turns": 0,
        "max_turns": max_turns,
        "done": False,
        "escalated": False,
        "tools_called": [],
        "faults": faults,
    }


# ---------------- output guard ----------------
# Risky case = a needed memory came back empty or unavailable, nothing was written, and no tool recall found
# anything. Only then a Claude grounding check runs; unsupported claims become an honest "No record yet".
GUARD_MIN_SECONDS = 6.0  # less time than this left: skip the Claude check and take the conservative path
FACT_MEMORY = ("long_term", "episodic", "tasks")
LABELS = {"long_term": "facts", "episodic": "past outcomes", "tasks": "tasks"}
GROUNDING_SCHEMA = {
    "type": "object",
    "properties": {
        "grounded": {"type": "boolean"},
        "unsupported_claims": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["grounded", "unsupported_claims"],
}


def _safe_answer(missed: list[str]) -> str:
    what = ", ".join(LABELS[m] for m in missed)
    return (f"No record yet. I don't have any stored {what} about that, so I won't guess. "
            "If you tell me, I'll remember it.")


def guard(state: dict, deps) -> dict:
    maybe_fail("guard", state)
    memory = state.get("memory") or {}
    answer = state.get("answer") or ""
    needed = [m for m in state.get("route", {}).get("memory", []) if m in FACT_MEMORY]
    missed = [m for m in needed if memory.get(m, {}).get("status") in ("miss", "unavailable")]
    unavailable = [m for m in needed if memory.get(m, {}).get("status") == "unavailable"]

    result = {"checked": False, "replaced": False}
    risky = (missed and len(missed) == len(needed) and not state.get("wrote_memory")
             and not state.get("tool_hits") and not state.get("escalated"))
    if risky and answer:
        try:
            left = seconds_left(state)
            if left is not None and left < GUARD_MIN_SECONDS:
                raise TimeoutError("not enough time left for the grounding check")
            verdict = deps.bedrock.forced_tool(
                load_prompt("grounding.md"),
                json.dumps({"memory": {m: memory.get(m, {}).get("status") for m in needed}, "answer": answer}),
                "check_grounding",
                "Report claims in the answer that memory does not support.",
                GROUNDING_SCHEMA,
            )
            claims = [str(c)[:200] for c in verdict.get("unsupported_claims") or []]
            result = {"checked": True, "replaced": False, "unsupported": claims[:5]}
            if not verdict.get("grounded", True) and claims:
                state["answer"] = _safe_answer(missed)
                result["replaced"] = True
                emit("GuardReplaced")
        except Exception as exc:  # noqa: BLE001 - incl. throttling: if the check can't run, be conservative
            result = {"checked": False, "replaced": False, "error": type(exc).__name__}
            if "no record" not in answer.lower():
                state["answer"] = _safe_answer(missed)
                result["replaced"] = True
                emit("GuardReplaced")

    if unavailable and "couldn't check" not in state.get("answer", "").lower():
        names = ", ".join(LABELS[m] for m in unavailable)
        state["answer"] = f"{state.get('answer', '').rstrip()}\n\n(Note: I couldn't check your {names} right now.)"

    state["guard"] = result
    return state


# ---------------- escalate ----------------
def escalate(state: dict, deps) -> dict:
    emit("Escalation")
    turns = int(state.get("turns", 0))
    reason = ("assistant ran out of time" if state.get("out_of_time")
              else f"assistant stopped after {turns} planning steps")
    blocked = []
    for task_id in dict.fromkeys(state.get("task_ids") or []):
        try:
            if block_task(state["user_id"], task_id, reason, deps).get("updated"):
                blocked.append(task_id)
        except Exception:  # noqa: BLE001,S112 - escalation must still reply
            continue

    partial = (state.get("answer") or "").strip()
    note = f" Here's what I have so far: {partial}" if partial else ""
    steps = f"{turns} planning step" + ("" if turns == 1 else "s")
    blocked_note = ""
    if blocked:
        blocked_note = " I marked 1 task as blocked." if len(blocked) == 1 else f" I marked {len(blocked)} tasks as blocked."
    lead = (f"I ran out of time after {steps} and stopped to avoid guessing." if state.get("out_of_time")
            else f"I'm stuck after {steps} and stopped to avoid guessing.")
    state["answer"] = f"{lead}{note}{blocked_note} What would you like me to do next?"
    state["escalated"] = True
    state["blocked_tasks"] = blocked
    state["done"] = True
    return state
