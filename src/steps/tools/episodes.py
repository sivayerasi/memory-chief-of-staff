"""Episodic memory in DynamoDB: action + outcome + success, keyed by a normalised action_key (ADR-006)."""
import json
import re

from boto3.dynamodb.conditions import Key
from errors import BedrockThrottled
from util import load_prompt, now_iso, plain, slug

KEY_RE = re.compile(r"^[a-z0-9_]{1,30}:[a-z0-9_]{1,40}$")
RECALL_LIMIT = 5
KEY_SCHEMA = {
    "type": "object",
    "properties": {"action_key": {"type": "string", "description": "verb:object, e.g. email:ravi"}},
    "required": ["action_key"],
}


def _table(deps):
    return deps.ddb.Table(deps.settings.episodes_table)


def _existing_keys(user_id: str, deps) -> list[str]:
    resp = _table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        ProjectionExpression="action_key",
        Limit=200,
    )
    return sorted({i["action_key"] for i in resp.get("Items", []) if "action_key" in i})


def _fallback_key(action: str) -> str:
    words = slug(action).split("_")
    return f"{words[0] or 'action'}:{'_'.join(words[1:3]) or 'general'}"[:71]


def action_key(user_id: str, action: str, deps, existing: list[str] | None = None) -> str:
    existing = _existing_keys(user_id, deps) if existing is None else existing
    prompt = load_prompt("normalize_action.md") + "\n\nExisting keys for this user (reuse when the meaning matches):\n"
    prompt += json.dumps(existing) if existing else "(none yet)"
    try:
        key = str(deps.bedrock.forced_tool(prompt, action, "action_key", "Normalise an action.", KEY_SCHEMA)
                  .get("action_key", "")).strip().lower()
    except BedrockThrottled:
        raise
    except Exception:  # noqa: BLE001 - fall back to a deterministic key
        key = ""
    return key if KEY_RE.match(key) else _fallback_key(action)


def store_episode(user_id: str, action: str, outcome: str, success: bool, deps) -> dict:
    action, outcome = str(action or "").strip()[:500], str(outcome or "").strip()[:1000]
    if not action or not outcome:
        return {"stored": False, "error": "action and outcome are required"}
    key = action_key(user_id, action, deps)
    saved_at = now_iso()
    _table(deps).put_item(Item={
        "user_id": user_id,
        "sk": f"{key}#{saved_at}",
        "action_key": key,
        "action": action,
        "outcome": outcome,
        "success": bool(success),
        "saved_at": saved_at,
    })
    return {"stored": True, "action_key": key, "saved_at": saved_at}


def recall_episodes(user_id: str, action: str, deps) -> list[dict]:
    existing = _existing_keys(user_id, deps)
    if not existing:
        return []  # no episodes at all: skip the Claude call
    key = action_key(user_id, action, deps, existing=existing)
    resp = _table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id) & Key("sk").begins_with(f"{key}#"),
        ScanIndexForward=False,
        Limit=RECALL_LIMIT,
    )
    fields = ("action_key", "action", "outcome", "success", "saved_at")
    return [{k: plain(i[k]) for k in fields if k in i} for i in resp.get("Items", [])]
