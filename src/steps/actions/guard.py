"""Output guard: no invented facts (ADR-002).

Walking skeleton: pass-through. The memory-miss rule arrives in build step 2.
"""
from faults import maybe_fail


def run(state: dict, deps) -> dict:
    maybe_fail("guard", state)
    state["guard"] = {"checked": False}
    return state
