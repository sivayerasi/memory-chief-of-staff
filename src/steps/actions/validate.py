"""Validate input at the trust boundary (CR-7) and initialise the chat state."""
import re
import uuid

from errors import InvalidInput
from util import now_iso

USER_ID_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
KNOWN_FAULTS = {"route", "fetch_memory", "agent_turn", "guard", "audit"}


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

    faults = []
    if deps.settings.test_mode:
        faults = [f for f in state.get("faults") or [] if f in KNOWN_FAULTS]

    return {
        "request_id": str(uuid.uuid4()),
        "user_id": user_id,
        "message": message,
        "received_at": now_iso(),
        "turns": 0,
        "done": False,
        "escalated": False,
        "tools_called": [],
        "faults": faults,
    }
