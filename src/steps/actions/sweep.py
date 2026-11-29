"""Follow-up sweep steps (ADR-004).

Walking skeleton: no tasks are claimed or emailed yet. Claim-first logic arrives in build step 4.
"""
from util import now_iso


def list_due_tasks(state: dict, deps) -> dict:
    return {"started_at": now_iso(), "tasks": []}


def claim_task(state: dict, deps) -> dict:
    return {"task": state, "claimed": False, "reason": "not_implemented"}


def group_by_user(state: dict, deps) -> dict:
    return {"started_at": state.get("started_at"), "claims": state.get("claims", []), "digests": []}


def send_digest(state: dict, deps) -> dict:
    return {"user_id": state.get("user_id"), "sent": False, "reason": "not_implemented"}


def audit_sweep(state: dict, deps) -> dict:
    started_at = state.get("started_at") or now_iso()
    summary = {
        "user_id": "_system",
        "sk": f"{started_at}#sweep",
        "kind": "sweep",
        "claims": len(state.get("claims") or []),
        "digests": len(state.get("digests") or []),
        "created_at": now_iso(),
    }
    deps.ddb.Table(deps.settings.audit_table).put_item(Item=summary)
    return {k: v for k, v in summary.items() if k not in ("user_id", "sk")}
