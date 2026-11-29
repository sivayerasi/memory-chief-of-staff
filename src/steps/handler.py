"""Steps Lambda entry point.

Two kinds of events:
- Step Functions: {"action": "<name>", "state": {...}} -> returns the new state
- API Gateway HTTP API (GET /api/tasks) -> returns an HTTP response
"""
import http_api
from actions import ACTIONS
from clients import get_deps
from errors import InvalidInput


def handler(event, _context):
    deps = get_deps()
    if isinstance(event, dict) and "http" in (event.get("requestContext") or {}):
        return http_api.handle(event, deps)

    action = event.get("action") if isinstance(event, dict) else None
    fn = ACTIONS.get(action)
    if fn is None:
        raise InvalidInput(f"unknown action: {action}")
    state = event.get("state") or {}
    if not isinstance(state, dict):
        raise InvalidInput("state must be an object")
    return fn(state, deps)
