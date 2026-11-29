"""Audit log: which memory type(s) were consulted for each query (Day-4 audit pattern)."""
from faults import maybe_fail
from util import now_iso


def run(state: dict, deps) -> dict:
    maybe_fail("audit", state)
    route = state.get("route") or {}
    memory = state.get("memory") or {}
    item = {
        "user_id": state["user_id"],
        "sk": f"{state['received_at']}#{state['request_id']}",
        "kind": "chat",
        "request_id": state["request_id"],
        "memory_types": route.get("memory", []),
        "route_reason": route.get("reason", ""),
        "route_fallback": bool(route.get("fallback", False)),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "tools_called": state.get("tools_called", []),
        "turns": int(state.get("turns", 0)),
        "escalated": bool(state.get("escalated", False)),
        "created_at": now_iso(),
    }
    deps.ddb.Table(deps.settings.audit_table).put_item(Item=item)
    state["audited"] = True
    return state
