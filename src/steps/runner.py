"""Local, in-process version of the chat state machine (same order and loop rules).

Used by unit tests, and as a fallback if Step Functions ever has to be removed (ADR-005).
"""
from actions import ACTIONS


def run_chat(payload: dict, deps) -> dict:
    state = ACTIONS["validate"](dict(payload), deps)
    state = ACTIONS["route"](state, deps)
    state = ACTIONS["fetch_memory"](state, deps)
    while True:
        state = ACTIONS["agent_turn"](state, deps)
        if state.get("done"):
            break
        if int(state.get("turns", 0)) >= deps.settings.max_turns:
            state = ACTIONS["escalate"](state, deps)
            break
    state = ACTIONS["guard"](state, deps)
    state = ACTIONS["audit"](state, deps)
    return ACTIONS["reply"](state, deps)
