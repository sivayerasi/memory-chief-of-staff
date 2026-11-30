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
        if int(state.get("turns", 0)) >= int(state.get("max_turns", deps.settings.max_turns)):
            state = ACTIONS["escalate"](state, deps)
            break
    state = ACTIONS["guard"](state, deps)
    state = ACTIONS["audit"](state, deps)
    return ACTIONS["reply"](state, deps)


def run_sweep(payload: dict, deps) -> dict:
    """Same order as the sweep state machine: list -> claim each -> group -> send each -> audit."""
    state = ACTIONS["list_due_tasks"](dict(payload), deps)
    state["claims"] = [ACTIONS["claim_task"](task, deps) for task in state["tasks"]]
    state = ACTIONS["group_by_user"](state, deps)
    state["sent"] = [ACTIONS["send_digest"](digest, deps) for digest in state["digests"]]
    return ACTIONS["audit_sweep"](state, deps)
