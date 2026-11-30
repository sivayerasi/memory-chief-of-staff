"""Catch path for any failed chat step: log the failure, then return an honest degraded reply.

Every request leaves an audit record, even when a step (including the normal Audit step) fails.
"""
import json

import metrics
from util import now_iso

DEGRADED = "Sorry, I couldn't complete that right now. I haven't guessed anything. Please try again."


def _cause(error: dict) -> str:
    cause = error.get("Cause") or ""
    try:
        cause = json.loads(cause).get("errorMessage", cause)
    except (ValueError, AttributeError):
        pass
    return str(cause)[:300]


def run(state: dict, deps) -> dict:
    error = state.get("error") or {}
    route = state.get("route") or {}
    memory = state.get("memory") or {}
    metrics.emit("ChatDegraded")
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
        "reply": DEGRADED,
        "degraded": True,
        "error": str(error.get("Error", "Unknown")),
        "memory_used": route.get("memory", []),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "tools_called": [t["tool"] for t in state.get("tools_called", [])],
        "turns": int(state.get("turns", 0)),
        "escalated": False,
    }
