"""Shape the final response for the page."""


def run(state: dict, deps) -> dict:
    route = state.get("route") or {}
    return {
        "request_id": state["request_id"],
        "reply": state.get("answer", ""),
        "memory_used": route.get("memory", []),
        "route_reason": route.get("reason", ""),
        "turns": int(state.get("turns", 0)),
        "escalated": bool(state.get("escalated", False)),
    }
