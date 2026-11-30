"""Validate input at the trust boundary (CR-7) and initialise the chat state."""
import re
import time
import uuid

from errors import InvalidInput
from faults import CHAT_FAULTS, TOOL_FAULTS, accept_faults
from util import now_iso

REQUEST_BUDGET_MS = 22_000
USER_ID_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")


def validate_user_id(value) -> str:
    user_id = str(value or "").strip()
    if not USER_ID_RE.match(user_id):
        raise InvalidInput("user_id must be 1-64 characters: letters, digits, _ . @ -")
    return user_id


def run(state: dict, deps) -> dict:
    user_id = validate_user_id(state.get("user_id"))
    message = str(state.get("message") or "").strip()
    if not message:
        raise InvalidInput("message is required")
    if len(message) > deps.settings.max_message_chars:
        raise InvalidInput(f"message must be at most {deps.settings.max_message_chars} characters")

    faults = accept_faults(state, deps, CHAT_FAULTS | TOOL_FAULTS)

    # A request may LOWER its own planning-turn cap (1..MAX_TURNS), never raise it.
    max_turns = deps.settings.max_turns
    requested = state.get("max_turns")
    if isinstance(requested, int) and not isinstance(requested, bool) and 1 <= requested < max_turns:
        max_turns = requested

    return {
        "request_id": str(uuid.uuid4()),
        "user_id": user_id,
        "message": message,
        "received_at": now_iso(),
        # The API waits 30 s and the Lambda stops at 29 s; the work budget is 22 s so a reply always fits.
        "deadline_ms": int(time.time() * 1000) + REQUEST_BUDGET_MS,
        "turns": 0,
        "max_turns": max_turns,
        "done": False,
        "escalated": False,
        "tools_called": [],
        "faults": faults,
    }
