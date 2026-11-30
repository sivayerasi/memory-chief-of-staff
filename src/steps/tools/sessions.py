"""Short-term memory persisted across sessions: last turns per user, 7-day TTL (ADR-008)."""
from boto3.dynamodb.conditions import Key
from util import now_epoch, now_iso

KEEP_MESSAGES = 10
TTL_SECONDS = 7 * 24 * 3600


def _table(deps):
    return deps.ddb.Table(deps.settings.sessions_table)


def load_recent(user_id: str, deps, limit: int = KEEP_MESSAGES) -> list[dict]:
    resp = _table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id), ScanIndexForward=False, Limit=limit
    )
    items = [{"role": i["role"], "text": i["text"], "at": i["at"]} for i in resp.get("Items", [])]
    return list(reversed(items))


def append(user_id: str, role: str, text: str, deps) -> None:
    at = now_iso()
    _table(deps).put_item(Item={
        "user_id": user_id,
        "sk": f"{at}#{role}",
        "role": role,
        "text": str(text)[:4000],
        "at": at,
        "expires_at": now_epoch() + TTL_SECONDS,
    })


def format_history(items: list[dict]) -> str:
    return "\n".join(f"- [{i['at']}] {i['role']}: {i['text']}" for i in items)


def clear(user_id: str, deps) -> int:
    """Delete this user's saved short-term messages only. Facts, tasks and episodes are untouched."""
    table = _table(deps)
    deleted = 0
    kwargs = {"KeyConditionExpression": Key("user_id").eq(user_id), "ProjectionExpression": "user_id, sk"}
    while True:
        resp = table.query(**kwargs)
        with table.batch_writer() as batch:
            for item in resp.get("Items", []):
                batch.delete_item(Key={"user_id": item["user_id"], "sk": item["sk"]})
                deleted += 1
        if "LastEvaluatedKey" not in resp:
            return deleted
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
