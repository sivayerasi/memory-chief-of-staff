"""Lambda entry point (the chat/API function and the follow-up function share this code).

Events:
- API Gateway HTTP API (payload v2):
    POST /api/chat   {user_id, message, ...}  -> runs the chat workflow, returns the reply JSON
    GET  /api/tasks?user_id=...               -> the open-tasks panel
- Direct invoke / EventBridge: {"workflow": "sweep", ...}   (the follow-up job; IAM-protected, not reachable from the web)
"""
import base64
import json

import workflow
from clients import get_deps
from common import InvalidInput
from guardrails import validate_user_id
from store import list_open_tasks

SWEEP_INPUT_KEYS = ("user_ids", "faults", "chaos_token")  # only used by tests, and only with the chaos token


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, default=str),
    }


def _json_body(event: dict) -> dict:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise InvalidInput("body must be JSON") from exc
    if not isinstance(body, dict):
        raise InvalidInput("body must be a JSON object")
    return body


def _chat(event: dict, deps) -> dict:
    try:
        payload = _json_body(event)
    except InvalidInput as exc:
        return _response(400, {"reply": workflow.INVALID_REPLY, "invalid": True, "detail": str(exc)})
    out = workflow.run_chat(payload, deps)
    return _response(400 if out.get("invalid") else 200, out)


def _http(event: dict, deps) -> dict:
    http = event.get("requestContext", {}).get("http", {})
    method, path = http.get("method"), event.get("rawPath")
    if method == "POST" and path == "/api/chat":
        return _chat(event, deps)
    if method == "GET" and path == "/api/tasks":
        try:
            user_id = validate_user_id((event.get("queryStringParameters") or {}).get("user_id"))
        except InvalidInput as exc:
            return _response(400, {"error": str(exc)})
        return _response(200, {"user_id": user_id, "tasks": list_open_tasks(user_id, deps)})
    return _response(404, {"error": "not found"})


def handler(event, _context):
    deps = get_deps()
    if isinstance(event, dict) and "http" in (event.get("requestContext") or {}):
        return _http(event, deps)
    if isinstance(event, dict) and event.get("workflow") == "sweep":
        return workflow.run_sweep({k: event[k] for k in SWEEP_INPUT_KEYS if k in event}, deps)
    raise InvalidInput("unknown event")
