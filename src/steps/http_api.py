"""GET /api/tasks?user_id=... for the open-tasks panel."""
import json

from actions.validate import validate_user_id
from errors import InvalidInput
from tools import list_open_tasks


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def handle(event: dict, deps) -> dict:
    http = event.get("requestContext", {}).get("http", {})
    if http.get("method") == "GET" and event.get("rawPath") == "/api/tasks":
        try:
            user_id = validate_user_id((event.get("queryStringParameters") or {}).get("user_id"))
        except InvalidInput as exc:
            return _response(400, {"error": str(exc)})
        return _response(200, {"user_id": user_id, "tasks": list_open_tasks(user_id, deps)})
    return _response(404, {"error": "not found"})
