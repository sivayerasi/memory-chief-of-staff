"""One agent turn = one Claude call with tools. The state machine loops until done or MAX_TURNS.

If Claude asks for tools, they run here and their results are added to the conversation,
so the next turn can use them. Every tool call is recorded with its memory type (audit).
"""
import json

from errors import BedrockThrottled
from faults import maybe_fail
from tools import TOOL_MEMORY, TOOL_SPECS, WRITE_TOOLS, run_tool
from util import load_prompt, now_iso

from actions.fetch_memory import memory_context

MAX_TOOL_RESULT_CHARS = 6000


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
    record = {"tool": name, "memory": TOOL_MEMORY.get(name, "unknown"), "ok": True}
    try:
        maybe_fail(f"tool:{name}", state)
        if name not in TOOL_SPECS:
            raise ValueError(f"unknown tool {name}")
        result = run_tool(name, args, state["user_id"], deps)
        status = "success"
        if name in WRITE_TOOLS:
            state["wrote_memory"] = True
        if name in ("recall_facts", "recall_episodes", "list_open_tasks") and result:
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
