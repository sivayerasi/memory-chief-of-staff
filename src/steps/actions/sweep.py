"""Proactive follow-up sweep with a frequency cap (ADR-004).

Claim first, then send: each due task is claimed with ONE conditional DynamoDB update that only
succeeds if no follow-up went out inside the window AND fewer than the max were sent. Two
overlapping sweeps can't both win, so a task can never get a duplicate reminder.
One digest email per user per sweep. SES sandbox: emails go to the verified demo address.
"""
import uuid
from datetime import UTC, datetime, timedelta

import metrics
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from faults import SWEEP_FAULTS, accept_faults, maybe_fail
from util import now_iso, plain

DUE_STATUSES = ("open", "blocked")
MAX_TASKS_PER_SWEEP = 100
TASK_FIELDS = ("user_id", "task_id", "title", "status", "due_at", "followup_count", "last_followup_at")


def _tasks(deps):
    return deps.ddb.Table(deps.settings.tasks_table)


def _audit(deps, user_id: str, kind: str, **fields) -> None:
    deps.ddb.Table(deps.settings.audit_table).put_item(Item={
        "user_id": user_id,
        "sk": f"{now_iso()}#{kind}#{uuid.uuid4().hex[:8]}",
        "kind": kind,
        "created_at": now_iso(),
        **fields,
    })


def list_due_tasks(state: dict, deps) -> dict:
    """Open/blocked tasks due now or earlier. Optional `user_ids` limits the sweep (used by tests)."""
    faults = accept_faults(state, deps, SWEEP_FAULTS)
    maybe_fail("list_due_tasks", {"faults": faults})
    now = now_iso()
    only = set(state.get("user_ids") or [])
    found = []
    for status in DUE_STATUSES:
        resp = _tasks(deps).query(
            IndexName="by_status_due",
            KeyConditionExpression=Key("status").eq(status) & Key("due_at").lte(now),
            Limit=MAX_TASKS_PER_SWEEP,
        )
        for item in resp.get("Items", []):
            if not only or item["user_id"] in only:
                task = {k: plain(item[k]) for k in TASK_FIELDS if k in item}
                task["faults"] = faults
                found.append(task)
    return {"started_at": now, "user_ids": sorted(only), "faults": faults, "tasks": found[:MAX_TASKS_PER_SWEEP]}


def claim_task(task: dict, deps) -> dict:
    """Atomic claim. Succeeds at most once per window, and at most FOLLOWUP_MAX_TOTAL times ever."""
    s = deps.settings
    maybe_fail("claim_task", task)  # before the update: a failed claim never sends anything
    now = datetime.now(UTC)
    cutoff = (now - timedelta(seconds=s.followup_window_seconds)).isoformat(timespec="milliseconds")
    result = {k: task.get(k) for k in ("user_id", "task_id", "title", "due_at")}
    try:
        resp = _tasks(deps).update_item(
            Key={"user_id": task["user_id"], "task_id": task["task_id"]},
            UpdateExpression="SET last_followup_at = :now, followup_count = if_not_exists(followup_count, :zero) + :one",
            ConditionExpression=(
                "#s IN (:open, :blocked) "
                "AND (attribute_not_exists(last_followup_at) OR last_followup_at < :cutoff) "
                "AND (attribute_not_exists(followup_count) OR followup_count < :max)"
            ),
            ExpressionAttributeNames={"#s": "status"},  # reserved word
            ExpressionAttributeValues={
                ":now": now.isoformat(timespec="milliseconds"), ":cutoff": cutoff, ":zero": 0, ":one": 1,
                ":max": s.followup_max_total, ":open": "open", ":blocked": "blocked",
            },
            ReturnValues="ALL_NEW",
        )
        result.update(claimed=True, reason="claimed", followup_count=plain(resp["Attributes"]["followup_count"]))
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        current = _tasks(deps).get_item(Key={"user_id": task["user_id"], "task_id": task["task_id"]}).get("Item", {})
        count = plain(current.get("followup_count", 0))
        if current.get("status") not in DUE_STATUSES:
            reason = "not_open"
        elif count >= s.followup_max_total:
            reason = "total_cap"
        else:
            reason = "window"
        result.update(claimed=False, reason=reason, followup_count=count)
    metrics.emit({"claimed": "FollowupClaimed", "window": "FollowupSkippedWindow",
                  "total_cap": "FollowupSkippedTotalCap"}.get(result["reason"], "FollowupSkippedNotOpen"))
    _audit(deps, task["user_id"], "followup_claim", task_id=task["task_id"], claimed=result["claimed"],
           reason=result["reason"], followup_count=result["followup_count"])
    return result


def group_by_user(state: dict, deps) -> dict:
    maybe_fail("group_by_user", state)
    claims = state.get("claims") or []
    faults = state.get("faults") or []
    by_user: dict[str, list[dict]] = {}
    for c in claims:
        if c.get("claimed"):
            by_user.setdefault(c["user_id"], []).append(
                {k: c.get(k) for k in ("task_id", "title", "due_at", "followup_count")})
    return {
        "started_at": state.get("started_at"),
        "faults": faults,
        "claims": claims,
        "digests": [{"user_id": u, "tasks": t, "faults": faults} for u, t in sorted(by_user.items())],
    }


def _body(user_id: str, tasks: list[dict], max_total: int) -> str:
    lines = [f"Hi {user_id}, here's your follow-up from your Chief of Staff.", "",
             "Still open:"]
    for t in tasks:
        lines.append(f"- {t['title']} (due {t.get('due_at')}) - reminder {t.get('followup_count')} of {max_total}")
    lines += ["", "Reply in the app to update or close these. You won't get more than one reminder per task per day."]
    return "\n".join(lines)


def send_digest(digest: dict, deps) -> dict:
    """One email per user per sweep. A failed send is logged, not retried inside the window."""
    s = deps.settings
    user_id, tasks = digest["user_id"], digest.get("tasks") or []
    task_ids = [t["task_id"] for t in tasks]
    subject = f"Follow-up: {len(tasks)} open task(s) for {user_id}"
    try:
        maybe_fail("send_digest", digest)
        resp = deps.ses.send_email(
            FromEmailAddress=s.sender_email,
            Destination={"ToAddresses": [s.sender_email]},  # SES sandbox: verified demo address only
            Content={"Simple": {"Subject": {"Data": subject},
                                "Body": {"Text": {"Data": _body(user_id, tasks, s.followup_max_total)}}}},
        )
        result = {"user_id": user_id, "sent": True, "task_ids": task_ids, "message_id": resp.get("MessageId")}
    except Exception as exc:  # noqa: BLE001 - errs toward NOT nagging: no resend inside the window
        result = {"user_id": user_id, "sent": False, "task_ids": task_ids, "error": type(exc).__name__}
    metrics.emit("FollowupEmailSent" if result["sent"] else "FollowupEmailFailed")
    _audit(deps, user_id, "followup_email", sent=result["sent"], task_ids=task_ids,
           message_id=result.get("message_id", ""), error=result.get("error", ""))
    return result


def audit_sweep(state: dict, deps) -> dict:
    maybe_fail("audit_sweep", state)
    claims = state.get("claims") or []
    sent = state.get("sent") or []
    summary = {
        "started_at": state.get("started_at") or now_iso(),
        "due": len(claims),
        "claimed": sum(1 for c in claims if c.get("claimed")),
        "skipped_window": sum(1 for c in claims if c.get("reason") == "window"),
        "skipped_total_cap": sum(1 for c in claims if c.get("reason") == "total_cap"),
        "emails_sent": sum(1 for e in sent if e.get("sent")),
        "emails_failed": sum(1 for e in sent if not e.get("sent")),
    }
    _audit(deps, "_system", "sweep", **summary)
    return summary


def audit_sweep_failure(state: dict, deps) -> dict:
    """Catch path for a failed sweep step: record it so no sweep failure goes unlogged."""
    error = state.get("error") or {}
    metrics.emit("SweepFailed")
    summary = {
        "failed": True,
        "error": str(error.get("Error", "Unknown"))[:100],
        "started_at": state.get("started_at") or now_iso(),
        "faults": state.get("faults") or [],
        "claimed": sum(1 for c in state.get("claims") or [] if c.get("claimed")),
        "emails_sent": sum(1 for e in state.get("sent") or [] if e.get("sent")),
    }
    _audit(deps, "_system", "sweep_failed", **summary)
    return summary
