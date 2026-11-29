"""One planning/answer turn. The state machine loops this until done or MAX_TURNS.

Walking skeleton: a single Claude answer with no tools. Tool use arrives in build step 2.
"""
from faults import maybe_fail
from util import load_prompt


def run(state: dict, deps) -> dict:
    maybe_fail("agent_turn", state)
    answer = deps.bedrock.text(
        load_prompt("system.md"),
        [{"role": "user", "content": [{"text": state["message"]}]}],
    )
    state["turns"] = int(state.get("turns", 0)) + 1
    state["answer"] = answer
    state["done"] = True
    return state
