"""Audit log (memory type per query, tools, guard) + persist the turn to short-term memory."""
import time

import metrics
from faults import maybe_fail
from tools import sessions
from util import now_iso

from actions.validate import REQUEST_BUDGET_MS


def run(state: dict, deps) -> dict:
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

    sessions.append(state["user_id"], "user", state["message"], deps)
    sessions.append(state["user_id"], "assistant", state.get("answer", ""), deps)

    metrics.emit("ChatCompleted")
    metrics.emit("ChatTurns", int(state.get("turns", 0)), "None")
    if state.get("deadline_ms"):
        started_ms = state["deadline_ms"] - REQUEST_BUDGET_MS
        metrics.emit("ChatLatencyMs", max(0, int(time.time() * 1000) - started_ms), "Milliseconds")

    state["audited"] = True
    state.pop("messages", None)  # not needed after this point; keeps the payload small
    return state
