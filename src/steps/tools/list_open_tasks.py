from decimal import Decimal

from boto3.dynamodb.conditions import Attr, Key

OPEN_STATUSES = ("open", "blocked")
FIELDS = ("task_id", "title", "status", "due_at", "followup_count", "last_followup_at", "blocked_reason")


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def list_open_tasks(user_id: str, deps, limit: int = 20) -> list[dict]:
    table = deps.ddb.Table(deps.settings.tasks_table)
    resp = table.query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        FilterExpression=Attr("status").is_in(list(OPEN_STATUSES)),
    )
    items = [{k: _plain(item[k]) for k in FIELDS if k in item} for item in resp.get("Items", [])]
    items.sort(key=lambda t: t.get("due_at") or "")
    return items[:limit]
