"""One agent turn = one Claude call with tools. The workflow (workflow.py) repeats it until done or the turn cap.

If Claude asks for tools, they run here and their results are added to the conversation,
so the next turn can use them. Every tool call is recorded with its memory type (audit).
"""
import json

import metrics
from errors import BedrockThrottled
from faults import maybe_fail
from tools import TOOL_MEMORY, TOOL_SPECS, WRITE_TOOLS, run_tool
from util import load_prompt, now_iso

from actions.fetch_memory import memory_context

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
        metrics.emit("ToolBlocked")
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


def run(state: dict, deps) -> dict:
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
