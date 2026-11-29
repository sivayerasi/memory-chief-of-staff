"""Tasks in DynamoDB. list_open_tasks is a spec tool; create/complete/block are additions (ADR-017)."""
import re
import uuid
from datetime import UTC, datetime, timedelta

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from util import now_iso, plain

OPEN_STATUSES = ("open", "blocked")
FIELDS = ("task_id", "title", "status", "due_at", "followup_count", "last_followup_at", "blocked_reason",
          "created_at")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _table(deps):
    return deps.ddb.Table(deps.settings.tasks_table)


def list_open_tasks(user_id: str, deps, limit: int = 20) -> list[dict]:
    resp = _table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        FilterExpression=Attr("status").is_in(list(OPEN_STATUSES)),
    )
    items = [{k: plain(item[k]) for k in FIELDS if k in item} for item in resp.get("Items", [])]
    items.sort(key=lambda t: t.get("due_at") or "")
    return items[:limit]


def create_task(user_id: str, title: str, due_at: str | None, deps) -> dict:
    title = str(title or "").strip()[:200]
    if not title:
        return {"created": False, "error": "title is required"}
    due = str(due_at or "").strip()
    if not DATE_RE.match(due):
        due = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
    task = {
        "user_id": user_id,
        "task_id": uuid.uuid4().hex[:10],
        "title": title,
        "status": "open",
        "due_at": due[:25],
        "followup_count": 0,
        "created_at": now_iso(),
    }
    _table(deps).put_item(Item=task)
    return {"created": True, **{k: task[k] for k in ("task_id", "title", "status", "due_at")}}


def _set_status(user_id: str, task_id: str, status: str, deps, **extra) -> dict:
    names = {"#s": "status"}  # "status" is a DynamoDB reserved word
    values = {":s": status, ":now": now_iso()}
    sets = ["#s = :s", "updated_at = :now"]
    for i, (k, v) in enumerate(extra.items()):
        sets.append(f"{k} = :x{i}")
        values[f":x{i}"] = v
    try:
        _table(deps).update_item(
            Key={"user_id": user_id, "task_id": str(task_id)},
            UpdateExpression="SET " + ", ".join(sets),
            ConditionExpression="attribute_exists(task_id)",
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return {"updated": False, "error": "no such task"}
        raise
    return {"updated": True, "task_id": task_id, "status": status}


def complete_task(user_id: str, task_id: str, deps) -> dict:
    return _set_status(user_id, task_id, "done", deps)


def block_task(user_id: str, task_id: str, reason: str, deps) -> dict:
    return _set_status(user_id, task_id, "blocked", deps, blocked_reason=str(reason)[:300])
