"""Route step: Claude states which memory the query needs (forced tool), code validates (ADR-002)."""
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
    maybe_fail("route", state)
    try:
        result = deps.bedrock.forced_tool(
            load_prompt("route.md"),
            state["message"],
            name="route_query",
            description="Declare which memory types are needed to answer this message.",
            schema=ROUTE_SCHEMA,
        )
        fallback = False
    except BedrockThrottled:
        raise  # let the state machine retry
    except Exception:  # noqa: BLE001 - any router failure degrades to "consult all memory"
        # Safe default: consult every memory rather than guess.
        result = {"memory": list(MEMORY_TYPES), "reason": "router unavailable; consulting all memory"}
        fallback = True

    memory = []
    for item in result.get("memory") or []:
        if item in MEMORY_TYPES and item not in memory:
            memory.append(item)
    if not memory:
        memory, fallback = list(MEMORY_TYPES), True

    state["route"] = {
        "memory": memory,
        "reason": str(result.get("reason", ""))[:300],
        "fallback": fallback,
    }
    return state
