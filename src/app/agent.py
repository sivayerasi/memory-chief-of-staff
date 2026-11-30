"""The Claude part of the chat flow: route, fetch memory, one agent turn.

- route:         Claude states which memory the question needs (forced tool), code validates (ADR-002)
- fetch_memory:  code fetches exactly those memories; no Claude call
- agent_turn:    one Claude call with tools; the workflow repeats it until done or the turn cap"""
import json

from common import BedrockThrottled, emit, load_prompt, now_iso
from faults import maybe_fail
from reconcile import format_facts
from store import format_history, list_open_tasks, load_recent, recall_facts_with_labels, recent_episodes
from tools import TOOL_MEMORY, TOOL_SPECS, WRITE_TOOLS, run_tool

# ---------------- route ----------------
MEMORY_TYPES = ("short_term", "long_term", "episodic", "tasks")

ROUTE_SCHEMA = {
    "type": "object",
    "properties": {
        "memory": {
            "type": "array",
            "items": {"type": "string", "enum": list(MEMORY_TYPES)},
            "minItems": 1,
        },
        "reason": {"type": "string"},
    },
    "required": ["memory", "reason"],
}


def route(state: dict, deps) -> dict:
    try:
        maybe_fail("route", state)  # inside the try: a broken router degrades to "consult all memory"
        result = deps.bedrock.forced_tool(
            load_prompt("route.md"),
            state["message"],
            name="route_query",
            description="Declare which memory types are needed to answer this message.",
            schema=ROUTE_SCHEMA,
        )
        fallback = False
    except Exception as exc:  # noqa: BLE001 - incl. throttling: consulting all memory is the safe default
        reason = "Claude busy" if isinstance(exc, BedrockThrottled) else "router unavailable"
        result = {"memory": list(MEMORY_TYPES), "reason": f"{reason}; consulting all memory"}
        fallback = True

    memory = []
    for item in result.get("memory") or []:
        if item in MEMORY_TYPES and item not in memory:
            memory.append(item)
    if not memory:
        memory, fallback = list(MEMORY_TYPES), True
    if fallback:
        emit("RouteFallback")

    state["route"] = {
        "memory": memory,
        "reason": str(result.get("reason", ""))[:300],
        "fallback": fallback,
    }
    return state


# ---------------- fetch memory ----------------
# Each result is hit, miss (answer must say "no record yet") or unavailable (degrade, never crash).
def _lookup(memory_type: str, state: dict, deps) -> tuple[list, dict]:
    user_id, message = state["user_id"], state["message"]
    if memory_type == "short_term":
        return load_recent(user_id, deps), {}
    if memory_type == "long_term":
        maybe_fail("memory_lambda", state)
        facts, labels = recall_facts_with_labels(user_id, message, deps)
        return facts, {"labels": labels}
    if memory_type == "episodic":
        items, keys = recent_episodes(user_id, deps)
        return items, {"keys": keys}
    if memory_type == "tasks":
        return list_open_tasks(user_id, deps), {}
    raise ValueError(memory_type)


def fetch_memory(state: dict, deps) -> dict:
    maybe_fail("fetch_memory", state)
    memory = {}
    for memory_type in state["route"]["memory"]:
        try:
            items, extra = _lookup(memory_type, state, deps)
            memory[memory_type] = {"status": "hit" if items else "miss", "items": items, **extra}
        except Exception as exc:  # noqa: BLE001 - a memory failure degrades, it never crashes the chat
            memory[memory_type] = {"status": "unavailable", "items": [], "error": type(exc).__name__}
        status = memory[memory_type]["status"]
        if status != "hit":
            emit("MemoryMiss" if status == "miss" else "MemoryUnavailable")
    state["memory"] = memory
    return state


def _episodes(items: list[dict]) -> str:
    return "\n".join(
        f"- [{e.get('saved_at')}] key={e.get('action_key')} {e.get('action')} -> {e.get('outcome')} "
        f"({'worked' if e.get('success') else 'did not work'})" for e in items
    )


def _tasks(items: list[dict]) -> str:
    return "\n".join(
        f"- task_id={t.get('task_id')} '{t.get('title')}' status={t.get('status')} due={t.get('due_at')}"
        for t in items
    )


def memory_context(memory: dict) -> str:
    """Render fetched memory for the prompt, saying explicitly what is missing."""
    renderers = {
        "short_term": ("RECENT CONVERSATION", format_history),
        "long_term": ("LONG-TERM FACTS", format_facts),
        "episodic": ("PAST ACTION OUTCOMES (most recent)", _episodes),
        "tasks": ("OPEN TASKS", _tasks),
    }
    sections = []
    for memory_type, (title, render) in renderers.items():
        if memory_type not in memory:
            continue
        entry = memory[memory_type]
        if entry["status"] == "hit":
            body = render(entry["items"])
        elif entry["status"] == "miss":
            body = "no record yet"
        else:
            body = "UNAVAILABLE right now (could not be checked). Do not guess; say you couldn't check it."
        if entry.get("labels"):
            body += "\nExisting fact labels (reuse in save_fact): " + ", ".join(
                f"{lab['subject']}/{lab['attribute']}" for lab in entry["labels"])
        if entry.get("keys"):
            body += "\nExisting action keys (reuse in store_episode/recall_episodes): " + ", ".join(entry["keys"])
        sections.append(f"## {title}\n{body}")
    return "\n\n".join(sections) if sections else "(no memory consulted)"


# ---------------- agent turn ----------------
MAX_TOOL_RESULT_CHARS = 6000

# Lookups are limited to the memory types the router chose (ADR-002), enforced here in code, not in the
# prompt. Writes (save a fact, create/complete a task, store an episode) follow the user's instruction
# and stay allowed.
READ_TOOLS = {"recall_facts", "recall_episodes", "list_open_tasks"}


def _first_message(state: dict) -> dict:
    text = (
        f"Current time (UTC): {now_iso()}\n\n"
        f"MEMORY (consulted: {', '.join(state['route']['memory'])})\n"
        f"{memory_context(state.get('memory') or {})}\n\n"
        f"USER MESSAGE:\n{state['message']}"
    )
    return {"role": "user", "content": [{"text": text}]}


def _tool_result(tool_use: dict, state: dict, deps) -> dict:
    name, args = tool_use.get("name", ""), tool_use.get("input") or {}
    memory_type = TOOL_MEMORY.get(name, "unknown")
    record = {"tool": name, "memory": memory_type, "ok": True}

    consulted = (state.get("route") or {}).get("memory", [])
    if name in READ_TOOLS and memory_type not in consulted:
        record.update(ok=False, blocked=True)
        state.setdefault("tools_called", []).append(record)
        emit("ToolBlocked")
        note = (f"{name} was not run: {memory_type} memory was not consulted for this question "
                f"(consulted: {', '.join(consulted)}). Answer only from the memory that was consulted. "
                f"Do not mention {memory_type} memory; if the user wants it, they can ask for it directly.")
        payload = json.dumps({"result": {"error": note}})
        return {"toolResult": {"toolUseId": tool_use["toolUseId"], "content": [{"text": payload}],
                               "status": "error"}}

    try:
        maybe_fail(f"tool:{name}", state)
        if name not in TOOL_SPECS:
            raise ValueError(f"unknown tool {name}")
        result = run_tool(name, args, state["user_id"], deps)
        status = "success"
        if name in WRITE_TOOLS:
            state["wrote_memory"] = True
        if name in READ_TOOLS and result:
            state["tool_hits"] = True
        if name in ("create_task", "complete_task") and isinstance(result, dict) and result.get("task_id"):
            state.setdefault("task_ids", []).append(result["task_id"])
    except BedrockThrottled:
        raise
    except Exception as exc:  # noqa: BLE001 - tool failure is reported to Claude, not raised
        result = {"error": f"{name} unavailable right now ({type(exc).__name__}). Do not guess."}
        status = "error"
        record["ok"] = False
    state.setdefault("tools_called", []).append(record)
    payload = json.dumps({"result": result}, default=str)[:MAX_TOOL_RESULT_CHARS]
    return {"toolResult": {"toolUseId": tool_use["toolUseId"], "content": [{"text": payload}], "status": status}}


def agent_turn(state: dict, deps) -> dict:
    maybe_fail("agent_turn", state)
    messages = state.get("messages") or [_first_message(state)]

    response = deps.bedrock.converse_tools(load_prompt("system.md"), messages, TOOL_SPECS)
    message = response["message"]
    messages.append(message)
    state["turns"] = int(state.get("turns", 0)) + 1

    tool_uses = [b["toolUse"] for b in message.get("content", []) if "toolUse" in b]
    text = "".join(b.get("text", "") for b in message.get("content", [])).strip()
    if text:
        state["answer"] = text

    if response["stop_reason"] == "tool_use" and tool_uses:
        messages.append({"role": "user", "content": [_tool_result(t, state, deps) for t in tool_uses]})
        state["done"] = False
    else:
        state["done"] = True
    state["messages"] = messages
    return state
