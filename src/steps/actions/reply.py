"""Shape the final response for the page."""


def run(state: dict, deps) -> dict:
    route = state.get("route") or {}
    memory = state.get("memory") or {}
    return {
        "request_id": state["request_id"],
        "reply": state.get("answer", ""),
        "memory_used": route.get("memory", []),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "route_reason": route.get("reason", ""),
        "tools_called": [t["tool"] for t in state.get("tools_called", [])],
        "turns": int(state.get("turns", 0)),
        "escalated": bool(state.get("escalated", False)),
    }
