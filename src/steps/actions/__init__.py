"""Action registry: the Step Functions `action` field maps to one of these functions."""
from actions import (
    agent_turn,
    audit,
    audit_failure,
    escalate,
    fetch_memory,
    guard,
    reply,
    route,
    sweep,
    validate,
)

ACTIONS = {
    # chat
    "validate": validate.run,
    "route": route.run,
    "fetch_memory": fetch_memory.run,
    "agent_turn": agent_turn.run,
    "escalate": escalate.run,
    "guard": guard.run,
    "audit": audit.run,
    "reply": reply.run,
    "audit_failure": audit_failure.run,
    # follow-up sweep
    "list_due_tasks": sweep.list_due_tasks,
    "claim_task": sweep.claim_task,
    "group_by_user": sweep.group_by_user,
    "send_digest": sweep.send_digest,
    "audit_sweep": sweep.audit_sweep,
    "audit_sweep_failure": sweep.audit_sweep_failure,
}
