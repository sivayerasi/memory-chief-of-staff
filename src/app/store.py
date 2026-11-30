"""Reads and writes of the four memories: facts (ChromaDB via the memory Lambda), episodes, tasks, short-term sessions."""
import json
import re
import uuid
from datetime import UTC, datetime, timedelta

from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from common import load_prompt, now_epoch, now_iso, plain, slug
from reconcile import reconcile

# ---------------- long-term facts (ADR-003) ----------------
# save_fact labels and supersedes; recall_facts returns one current value per topic.
# Labels normally come from Claude inside the save_fact call; only if missing is a separate labelling call made.
LABEL_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string", "description": "Who or what the fact is about, e.g. 'ravi', 'me'."},
        "attribute": {"type": "string", "description": "Which property, e.g. 'location', 'manager'."},
        "value": {"type": "string", "description": "The value, e.g. 'Mumbai'."},
    },
    "required": ["subject", "attribute", "value"],
}


def _label(user_id: str, text: str, deps) -> dict:
    existing = deps.memory.call({"op": "labels", "user_id": user_id}).get("labels", [])
    prompt = load_prompt("label_fact.md") + "\n\nExisting labels for this user (reuse when the meaning matches):\n"
    prompt += json.dumps(existing) if existing else "(none yet)"
    try:
        return deps.bedrock.forced_tool(prompt, text, "label_fact", "Label a fact.", LABEL_SCHEMA)
    except Exception:  # noqa: BLE001 - incl. throttling: unlabelled save still works; recall's safety net applies
        return {}


def save_fact(user_id: str, text: str, deps, subject=None, attribute=None, value=None) -> dict:
    text = str(text or "").strip()
    if not text:
        return {"saved": False, "error": "text is required"}
    if str(subject or "").strip() and str(attribute or "").strip():
        label, labelled_by = {"subject": subject, "attribute": attribute, "value": value or ""}, "inline"
    else:
        label, labelled_by = _label(user_id, text, deps), "separate_call"
    result = deps.memory.call({"op": "save", "user_id": user_id, "text": text, "label": label})
    return {
        "saved": True,
        "saved_at": result.get("saved_at"),
        "label": label,
        "labelled_by": labelled_by,
        "replaced": [{"text": s["text"], "saved_at": s["saved_at"]} for s in result.get("superseded", [])],
    }


def recall_facts_with_labels(user_id: str, query: str, deps) -> tuple[list[dict], list[dict]]:
    result = deps.memory.call(
        {"op": "recall", "user_id": user_id, "query": str(query or "")[:1000] or "facts",
         "k": deps.settings.recall_max, "include_labels": True}
    )
    return reconcile(result.get("matches", [])), result.get("labels", [])


def recall_facts(user_id: str, query: str, deps) -> list[dict]:
    return recall_facts_with_labels(user_id, query, deps)[0]


# ---------------- episodes (ADR-006) ----------------
# action + outcome + success, keyed by a normalised action_key.
KEY_RE = re.compile(r"^[a-z0-9_]{1,30}:[a-z0-9_]{1,40}$")
RECALL_LIMIT = 5
RECENT_LIMIT = 10
EPISODE_FIELDS = ("action_key", "action", "outcome", "success", "saved_at")
KEY_SCHEMA = {
    "type": "object",
    "properties": {"action_key": {"type": "string", "description": "verb:object, e.g. email:ravi"}},
    "required": ["action_key"],
}


def _episodes_table(deps):
    return deps.ddb.Table(deps.settings.episodes_table)


def _items(resp) -> list[dict]:
    return [{k: plain(i[k]) for k in EPISODE_FIELDS if k in i} for i in resp.get("Items", [])]


def existing_keys(user_id: str, deps) -> list[str]:
    resp = _episodes_table(deps).query(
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
    _episodes_table(deps).put_item(Item={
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
    resp = _episodes_table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id) & Key("sk").begins_with(f"{key}#"),
        ScanIndexForward=False,
        Limit=RECALL_LIMIT,
    )
    return _items(resp)


def recent_episodes(user_id: str, deps) -> tuple[list[dict], list[str]]:
    """Pre-fetch for the episodic route: latest outcomes + existing keys, no Claude call."""
    resp = _episodes_table(deps).query(KeyConditionExpression=Key("user_id").eq(user_id), Limit=200)
    items = sorted(_items(resp), key=lambda e: e.get("saved_at", ""), reverse=True)
    keys = sorted({e["action_key"] for e in items if e.get("action_key")})
    return items[:RECENT_LIMIT], keys


# ---------------- tasks (ADR-017) ----------------
OPEN_STATUSES = ("open", "blocked")
TASK_FIELDS = ("task_id", "title", "status", "due_at", "followup_count", "last_followup_at", "blocked_reason",
          "created_at")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _tasks_table(deps):
    return deps.ddb.Table(deps.settings.tasks_table)


def list_open_tasks(user_id: str, deps, limit: int = 20) -> list[dict]:
    resp = _tasks_table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id),
        FilterExpression=Attr("status").is_in(list(OPEN_STATUSES)),
    )
    items = [{k: plain(item[k]) for k in TASK_FIELDS if k in item} for item in resp.get("Items", [])]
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
    _tasks_table(deps).put_item(Item=task)
    return {"created": True, **{k: task[k] for k in ("task_id", "title", "status", "due_at")}}


def _set_status(user_id: str, task_id: str, status: str, deps, **extra) -> dict:
    names = {"#s": "status"}  # "status" is a DynamoDB reserved word
    values = {":s": status, ":now": now_iso()}
    sets = ["#s = :s", "updated_at = :now"]
    for i, (k, v) in enumerate(extra.items()):
        sets.append(f"{k} = :x{i}")
        values[f":x{i}"] = v
    try:
        _tasks_table(deps).update_item(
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


# ---------------- short-term sessions: last turns per user, 7-day TTL (ADR-008) ----------------
KEEP_MESSAGES = 10
TTL_SECONDS = 7 * 24 * 3600


def _sessions_table(deps):
    return deps.ddb.Table(deps.settings.sessions_table)


def load_recent(user_id: str, deps, limit: int = KEEP_MESSAGES) -> list[dict]:
    resp = _sessions_table(deps).query(
        KeyConditionExpression=Key("user_id").eq(user_id), ScanIndexForward=False, Limit=limit
    )
    items = [{"role": i["role"], "text": i["text"], "at": i["at"]} for i in resp.get("Items", [])]
    return list(reversed(items))


def save_message(user_id: str, role: str, text: str, deps) -> None:
    at = now_iso()
    _sessions_table(deps).put_item(Item={
        "user_id": user_id,
        "sk": f"{at}#{role}",
        "role": role,
        "text": str(text)[:4000],
        "at": at,
        "expires_at": now_epoch() + TTL_SECONDS,
    })


def format_history(items: list[dict]) -> str:
    return "\n".join(f"- [{i['at']}] {i['role']}: {i['text']}" for i in items)
