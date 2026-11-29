"""Turn cap reached: stop, mark touched tasks blocked, ask the user (ADR-009). No email."""
from tools.tasks import block_task


def run(state: dict, deps) -> dict:
    turns = int(state.get("turns", 0))
    reason = f"assistant stopped after {turns} planning steps"
    blocked = []
    for task_id in dict.fromkeys(state.get("task_ids") or []):
        try:
            if block_task(state["user_id"], task_id, reason, deps).get("updated"):
                blocked.append(task_id)
        except Exception:  # noqa: BLE001,S112 - escalation must still reply
            continue

    partial = (state.get("answer") or "").strip()
    note = f" Here's what I have so far: {partial}" if partial else ""
    blocked_note = f" I marked {len(blocked)} task(s) as blocked." if blocked else ""
    state["answer"] = (
        f"I'm stuck after {turns} planning steps and stopped to avoid guessing.{note}{blocked_note} "
        "What would you like me to do next?"
    )
    state["escalated"] = True
    state["blocked_tasks"] = blocked
    state["done"] = True
    return state
