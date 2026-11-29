"""The 5 spec tools: schemas (for Claude) and implementations."""
from tools.list_open_tasks import list_open_tasks

TOOL_SPECS = {
    "recall_facts": {
        "description": "Semantic recall of long-term facts and preferences (max 5).",
        "schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    "save_fact": {
        "description": "Store a durable fact or preference; it is timestamped automatically.",
        "schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    "recall_episodes": {
        "description": "Recall outcomes of past actions similar to the given action.",
        "schema": {"type": "object", "properties": {"action": {"type": "string"}}, "required": ["action"]},
    },
    "store_episode": {
        "description": "Save an action, its outcome, and whether it succeeded.",
        "schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "outcome": {"type": "string"},
                "success": {"type": "boolean"},
            },
            "required": ["action", "outcome", "success"],
        },
    },
    "list_open_tasks": {
        "description": "Return the user's unresolved tasks.",
        "schema": {"type": "object", "properties": {"user_id": {"type": "string"}}, "required": ["user_id"]},
    },
}

__all__ = ["TOOL_SPECS", "list_open_tasks"]
