"""Turn cap reached: stop and ask the user (ADR-009). Task blocking arrives in build step 2."""


def run(state: dict, deps) -> dict:
    partial = (state.get("answer") or "").strip()
    note = f" Here's what I have so far: {partial}" if partial else ""
    state["answer"] = (
        f"I'm stuck after {state.get('turns', 0)} planning steps and stopped to avoid guessing.{note} "
        "What would you like me to do next?"
    )
    state["escalated"] = True
    state["done"] = True
    return state
