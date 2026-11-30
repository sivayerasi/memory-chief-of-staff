"""Audit log: one record per message (also for failed ones), plus short-term memory of the turn."""
import json
import time

from common import emit, now_iso
from faults import maybe_fail
from guardrails import REQUEST_BUDGET_MS
from store import save_message


def audit(state: dict, deps) -> dict:
    maybe_fail("audit", state)
    route = state.get("route") or {}
    memory = state.get("memory") or {}
    item = {
        "user_id": state["user_id"],
        "sk": f"{state['received_at']}#{state['request_id']}",
        "kind": "chat",
        "request_id": state["request_id"],
        "message": state["message"][:500],
        "memory_types": route.get("memory", []),
        "route_reason": route.get("reason", ""),
        "route_fallback": bool(route.get("fallback", False)),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "memory_hits": {k: len(v.get("items") or []) for k, v in memory.items()},
        "tools_called": state.get("tools_called", []),
        "turns": int(state.get("turns", 0)),
        "escalated": bool(state.get("escalated", False)),
        "blocked_tasks": state.get("blocked_tasks", []),
        "guard": state.get("guard", {}),
        "faults": state.get("faults", []),
        "created_at": now_iso(),
    }
    deps.ddb.Table(deps.settings.audit_table).put_item(Item=item)

    save_message(state["user_id"], "user", state["message"], deps)
    save_message(state["user_id"], "assistant", state.get("answer", ""), deps)

    emit("ChatCompleted")
    emit("ChatTurns", int(state.get("turns", 0)), "None")
    if state.get("deadline_ms"):
        started_ms = state["deadline_ms"] - REQUEST_BUDGET_MS
        emit("ChatLatencyMs", max(0, int(time.time() * 1000) - started_ms), "Milliseconds")

    state["audited"] = True
    state.pop("messages", None)  # not needed after this point; keeps the payload small
    return state


# ---------------- failure path ----------------
# Every request leaves an audit record, even when a step (including the normal audit) fails.
DEGRADED_REPLY = "Sorry, I couldn't complete that right now. I haven't guessed anything. Please try again."


def _cause(error: dict) -> str:
    cause = error.get("Cause") or ""
    try:
        cause = json.loads(cause).get("errorMessage", cause)
    except (ValueError, AttributeError):
        pass
    return str(cause)[:300]


def audit_failure(state: dict, deps) -> dict:
    error = state.get("error") or {}
    route = state.get("route") or {}
    memory = state.get("memory") or {}
    emit("ChatDegraded")
    if state.get("user_id") and state.get("request_id"):
        deps.ddb.Table(deps.settings.audit_table).put_item(Item={
            "user_id": state["user_id"],
            "sk": f"{state.get('received_at') or now_iso()}#{state['request_id']}",
            "kind": "chat_failed",
            "request_id": state["request_id"],
            "message": str(state.get("message", ""))[:500],
            "error": str(error.get("Error", "Unknown"))[:100],
            "cause": _cause(error),
            "faults": state.get("faults", []),
            "memory_types": route.get("memory", []),
            "memory_status": {k: v.get("status", "") for k, v in memory.items()},
            "tools_called": state.get("tools_called", []),
            "turns": int(state.get("turns", 0)),
            "created_at": now_iso(),
        })
    return {
        "request_id": state.get("request_id", ""),
        "reply": DEGRADED_REPLY,
        "degraded": True,
        "error": str(error.get("Error", "Unknown")),
        "memory_used": route.get("memory", []),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "tools_called": [t["tool"] for t in state.get("tools_called", [])],
        "turns": int(state.get("turns", 0)),
        "escalated": False,
    }
