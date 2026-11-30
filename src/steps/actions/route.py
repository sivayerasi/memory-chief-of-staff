"""Route step: Claude states which memory the query needs (forced tool), code validates (ADR-002)."""
import metrics
from errors import BedrockThrottled
from faults import maybe_fail
from util import load_prompt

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


def run(state: dict, deps) -> dict:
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
        metrics.emit("RouteFallback")

    state["route"] = {
        "memory": memory,
        "reason": str(result.get("reason", ""))[:300],
        "fallback": fallback,
    }
    return state
