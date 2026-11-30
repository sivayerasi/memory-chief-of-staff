"""Lambda entry point (the chat/API function and the follow-up function share this code).

Events:
- API Gateway HTTP API: POST /api/chat, GET /api/tasks      (http_api.py)
- Direct invoke / EventBridge: {"workflow": "sweep", ...}   (the follow-up job; IAM-protected, not reachable from the web)
"""
import http_api
import workflow
from clients import get_deps
from errors import InvalidInput

SWEEP_INPUT_KEYS = ("user_ids", "faults", "chaos_token")  # only used by tests, and only with the chaos token


def handler(event, _context):
    deps = get_deps()
    if isinstance(event, dict) and "http" in (event.get("requestContext") or {}):
        return http_api.handle(event, deps)
    if isinstance(event, dict) and event.get("workflow") == "sweep":
        return workflow.run_sweep({k: event[k] for k in SWEEP_INPUT_KEYS if k in event}, deps)
    raise InvalidInput("unknown event")
