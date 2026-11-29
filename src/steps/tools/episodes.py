"""Episodic memory in DynamoDB: action + outcome + success, keyed by a normalised action_key (ADR-006).

Claude normally passes action_key inside the tool call (existing keys are shown in MEMORY).
Only if it's missing or malformed is a separate normalising call made.
"""
import json
import re

from boto3.dynamodb.conditions import Key
from util import load_prompt, now_iso, plain, slug

KEY_RE = re.compile(r"^[a-z0-9_]{1,30}:[a-z0-9_]{1,40}$")
RECALL_LIMIT = 5
RECENT_LIMIT = 10
FIELDS = ("action_key", "action", "outcome", "success", "saved_at")
KEY_SCHEMA = {
    "type": "object",
    "properties": {"action_key": {"type": "string", "description": "verb:object, e.g. email:ravi"}},
    "required": ["action_key"],
}


def _table(deps):
    return deps.ddb.Table(deps.settings.episodes_table)


def _items(resp) -> list[dict]:
    return [{k: plain(i[k]) for k in FIELDS if k in i} for i in resp.get("Items", [])]


def existing_keys(user_id: str, deps) -> list[str]:
    resp = _table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        ProjectionExpression="action_key",
        Limit=200,
    )
    return sorted({i["action_key"] for i in resp.get("Items", []) if "action_key" in i})


def _fallback_key(action: str) -> str:
    words = slug(action).split("_")
    return f"{words[0] or 'action'}:{'_'.join(words[1:3]) or 'general'}"[:71]


def _clean(key) -> str:
    key = str(key or "").strip().lower()
    return key if KEY_RE.match(key) else ""


def action_key(user_id: str, action: str, deps, existing: list[str] | None = None) -> str:
    existing = existing_keys(user_id, deps) if existing is None else existing
    prompt = load_prompt("normalize_action.md") + "\n\nExisting keys for this user (reuse when the meaning matches):\n"
    prompt += json.dumps(existing) if existing else "(none yet)"
    try:
        key = _clean(deps.bedrock.forced_tool(prompt, action, "action_key", "Normalise an action.", KEY_SCHEMA)
                     .get("action_key"))
    except Exception:  # noqa: BLE001 - incl. throttling: fall back to a deterministic key
        key = ""
    return key or _fallback_key(action)


def store_episode(user_id: str, action: str, outcome: str, success: bool, deps, key: str | None = None) -> dict:
    action, outcome = str(action or "").strip()[:500], str(outcome or "").strip()[:1000]
    if not action or not outcome:
        return {"stored": False, "error": "action and outcome are required"}
    key = _clean(key) or action_key(user_id, action, deps)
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


def recall_episodes(user_id: str, action: str, deps, key: str | None = None) -> list[dict]:
    existing = existing_keys(user_id, deps)
    if not existing:
        return []  # no episodes at all: skip the Claude call
    key = _clean(key)
    if key not in existing:
        key = action_key(user_id, action, deps, existing=existing)
    resp = _table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id) & Key("sk").begins_with(f"{key}#"),
        ScanIndexForward=False,
        Limit=RECALL_LIMIT,
    )
    return _items(resp)


def recent_episodes(user_id: str, deps) -> tuple[list[dict], list[str]]:
    """Pre-fetch for the episodic route: latest outcomes + existing keys, no Claude call."""
    resp = _table(deps).query(KeyConditionExpression=Key("user_id").eq(user_id), Limit=200)
    items = sorted(_items(resp), key=lambda e: e.get("saved_at", ""), reverse=True)
    keys = sorted({e["action_key"] for e in items if e.get("action_key")})
    return items[:RECENT_LIMIT], keys
