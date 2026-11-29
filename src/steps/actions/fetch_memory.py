"""Fetch the memory types chosen by the route step.

Walking skeleton: records what would be fetched. Real lookups arrive in build step 2.
"""
from faults import maybe_fail


def run(state: dict, deps) -> dict:
    maybe_fail("fetch_memory", state)
    state["memory"] = {m: {"status": "not_implemented", "items": []} for m in state["route"]["memory"]}
    return state
