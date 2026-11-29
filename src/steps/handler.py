"""Steps Lambda entry point.

Two kinds of events:
- Step Functions: {"action": "<name>", "state": {...}} -> returns the new state
- API Gateway HTTP API (GET /api/tasks) -> returns an HTTP response
"""
import time

import http_api
from actions import ACTIONS
from clients import get_deps
from errors import InvalidInput

LAMBDA_SAFETY_MS = 2000  # leave time to return before the Lambda timeout


def _seconds_left(state: dict, context) -> float | None:
    limits = []
    if state.get("deadline_ms"):
        limits.append(state["deadline_ms"] / 1000 - time.time())
    if context is not None and hasattr(context, "get_remaining_time_in_millis"):
        limits.append((context.get_remaining_time_in_millis() - LAMBDA_SAFETY_MS) / 1000)
    return min(limits) if limits else None


def handler(event, context):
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
    if hasattr(deps.bedrock, "set_deadline"):
        deps.bedrock.set_deadline(_seconds_left(state, context))
    return fn(state, deps)
