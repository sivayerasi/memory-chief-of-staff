"""Turn cap reached: stop, mark touched tasks blocked, ask the user (ADR-009). No email."""
import metrics
from tools.tasks import block_task


def run(state: dict, deps) -> dict:
    metrics.emit("Escalation")
    turns = int(state.get("turns", 0))
    reason = ("assistant ran out of time" if state.get("out_of_time")
              else f"assistant stopped after {turns} planning steps")
    blocked = []
    for task_id in dict.fromkeys(state.get("task_ids") or []):
        try:
            if block_task(state["user_id"], task_id, reason, deps).get("updated"):
                blocked.append(task_id)
        except Exception:  # noqa: BLE001,S112 - escalation must still reply
            continue

    partial = (state.get("answer") or "").strip()
    note = f" Here's what I have so far: {partial}" if partial else ""
    steps = f"{turns} planning step" + ("" if turns == 1 else "s")
    blocked_note = ""
    if blocked:
        blocked_note = " I marked 1 task as blocked." if len(blocked) == 1 else f" I marked {len(blocked)} tasks as blocked."
    lead = (f"I ran out of time after {steps} and stopped to avoid guessing." if state.get("out_of_time")
            else f"I'm stuck after {steps} and stopped to avoid guessing.")
    state["answer"] = f"{lead}{note}{blocked_note} What would you like me to do next?"
    state["escalated"] = True
    state["blocked_tasks"] = blocked
    state["done"] = True
    return state
