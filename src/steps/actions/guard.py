"""Output guard: no invented facts (ADR-002).

Risky case = a needed memory came back empty or unavailable, nothing was written, and no
tool recall found anything. Only then a Claude grounding check runs; unsupported claims
replace the answer with an honest "no record yet".
"""
import json

import metrics
from faults import maybe_fail
from util import load_prompt, seconds_left

GUARD_MIN_SECONDS = 6.0  # less time than this left: skip the Claude check and take the conservative path
FACT_MEMORY = ("long_term", "episodic", "tasks")
LABELS = {"long_term": "facts", "episodic": "past outcomes", "tasks": "tasks"}
SCHEMA = {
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


def run(state: dict, deps) -> dict:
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
                SCHEMA,
            )
            claims = [str(c)[:200] for c in verdict.get("unsupported_claims") or []]
            result = {"checked": True, "replaced": False, "unsupported": claims[:5]}
            if not verdict.get("grounded", True) and claims:
                state["answer"] = _safe_answer(missed)
                result["replaced"] = True
                metrics.emit("GuardReplaced")
        except Exception as exc:  # noqa: BLE001 - incl. throttling: if the check can't run, be conservative
            result = {"checked": False, "replaced": False, "error": type(exc).__name__}
            if "no record" not in answer.lower():
                state["answer"] = _safe_answer(missed)
                result["replaced"] = True
                metrics.emit("GuardReplaced")

    if unavailable and "couldn't check" not in state.get("answer", "").lower():
        names = ", ".join(LABELS[m] for m in unavailable)
        state["answer"] = f"{state.get('answer', '').rstrip()}\n\n(Note: I couldn't check your {names} right now.)"

    state["guard"] = result
    return state
