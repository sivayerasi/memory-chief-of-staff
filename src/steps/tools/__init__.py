"""Tools Claude can call: the 5 spec tools plus create_task / complete_task (ADR-017).

Required inputs match the spec exactly. Optional extras (labels on save_fact, action_key on
episode tools) let Claude do the labelling inside the same call, saving a Claude request.
user_id is always taken from the validated request, never from the model.
"""
from tools.episodes import recall_episodes, store_episode
from tools.facts import recall_facts, save_fact
from tools.tasks import complete_task, create_task, list_open_tasks

_KEY_DESC = ("Optional verb:object key, e.g. 'email:ravi'. Reuse an existing key from MEMORY when the "
             "meaning matches.")

TOOL_SPECS = {
    "recall_facts": {
        "description": "Semantic recall of long-term facts and preferences (max 5). Newest value wins.",
        "schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    "save_fact": {
        "description": "Store a durable fact or preference the user states; it is timestamped automatically "
                       "and replaces older facts with the same subject and attribute.",
        "schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "One short self-contained sentence."},
                "subject": {"type": "string", "description": "Optional label: who/what, e.g. 'ravi', 'me'. "
                                                             "Reuse an existing label from MEMORY."},
                "attribute": {"type": "string", "description": "Optional label: which property, e.g. "
                                                               "'location', 'meeting_time'. Reuse existing."},
                "value": {"type": "string", "description": "Optional label: the value, e.g. 'Mumbai'."},
            },
            "required": ["text"],
        },
    },
    "recall_episodes": {
        "description": "Recall outcomes of past actions similar to the given action.",
        "schema": {
            "type": "object",
            "properties": {"action": {"type": "string"}, "action_key": {"type": "string", "description": _KEY_DESC}},
            "required": ["action"],
        },
    },
    "store_episode": {
        "description": "Save an action, its outcome, and whether it succeeded.",
        "schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "outcome": {"type": "string"},
                "success": {"type": "boolean"},
                "action_key": {"type": "string", "description": _KEY_DESC},
            },
            "required": ["action", "outcome", "success"],
        },
    },
    "list_open_tasks": {
        "description": "Return the user's unresolved tasks.",
        "schema": {"type": "object", "properties": {"user_id": {"type": "string"}}, "required": ["user_id"]},
    },
    "create_task": {
        "description": "Create a task to track and follow up on. due_at is a date (YYYY-MM-DD), optional.",
        "schema": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "due_at": {"type": "string"}},
            "required": ["title"],
        },
    },
    "complete_task": {
        "description": "Mark a task done so follow-ups stop. Use the task_id from list_open_tasks.",
        "schema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
}

TOOL_MEMORY = {
    "recall_facts": "long_term",
    "save_fact": "long_term",
    "recall_episodes": "episodic",
    "store_episode": "episodic",
    "list_open_tasks": "tasks",
    "create_task": "tasks",
    "complete_task": "tasks",
}

WRITE_TOOLS = {"save_fact", "store_episode", "create_task", "complete_task"}


def run_tool(name: str, args: dict, user_id: str, deps):
    if name == "recall_facts":
        return recall_facts(user_id, args.get("query", ""), deps)
    if name == "save_fact":
        return save_fact(user_id, args.get("text", ""), deps,
                         subject=args.get("subject"), attribute=args.get("attribute"), value=args.get("value"))
    if name == "recall_episodes":
        return recall_episodes(user_id, args.get("action", ""), deps, key=args.get("action_key"))
    if name == "store_episode":
        return store_episode(user_id, args.get("action", ""), args.get("outcome", ""),
                             bool(args.get("success", False)), deps, key=args.get("action_key"))
    if name == "list_open_tasks":
        return list_open_tasks(user_id, deps)
    if name == "create_task":
        return create_task(user_id, args.get("title", ""), args.get("due_at"), deps)
    if name == "complete_task":
        return complete_task(user_id, args.get("task_id", ""), deps)
    raise ValueError(f"unknown tool {name}")


__all__ = ["TOOL_MEMORY", "TOOL_SPECS", "WRITE_TOOLS", "list_open_tasks", "run_tool"]
