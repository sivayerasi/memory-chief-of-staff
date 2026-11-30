"""HTTP routes handled by the steps Lambda:
GET  /api/tasks?user_id=...        open-tasks panel
POST /api/session/reset {user_id}  "New conversation": clear saved short-term messages only
"""
import base64
import json

import metrics
from actions.validate import validate_user_id
from errors import InvalidInput
from tools import list_open_tasks, sessions
from util import now_iso


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def _json_body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise InvalidInput("body must be JSON") from exc
    if not isinstance(body, dict):
        raise InvalidInput("body must be a JSON object")
    return body


def _reset_session(event: dict, deps) -> dict:
    try:
        user_id = validate_user_id(_json_body(event).get("user_id"))
    except InvalidInput as exc:
        return _response(400, {"error": str(exc)})
    deleted = sessions.clear(user_id, deps)
    deps.ddb.Table(deps.settings.audit_table).put_item(Item={
        "user_id": user_id,
        "sk": f"{now_iso()}#session_reset",
        "kind": "session_reset",
        "messages_deleted": deleted,
        "created_at": now_iso(),
    })
    metrics.emit("SessionReset")
    return _response(200, {"user_id": user_id, "messages_deleted": deleted,
                           "kept": ["facts", "tasks", "past outcomes"]})


def handle(event: dict, deps) -> dict:
    http = event.get("requestContext", {}).get("http", {})
    method, path = http.get("method"), event.get("rawPath")
    if method == "GET" and path == "/api/tasks":
        try:
            user_id = validate_user_id((event.get("queryStringParameters") or {}).get("user_id"))
        except InvalidInput as exc:
            return _response(400, {"error": str(exc)})
        return _response(200, {"user_id": user_id, "tasks": list_open_tasks(user_id, deps)})
    if method == "POST" and path == "/api/session/reset":
        return _reset_session(event, deps)
    return _response(404, {"error": "not found"})
