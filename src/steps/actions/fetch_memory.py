"""Fetch every memory type chosen by the route step.

Each result is "hit", "miss" (nothing stored: answer must say "no record yet"),
or "unavailable" (lookup failed: degrade gracefully, never crash).
"""
from faults import maybe_fail
from reconcile import format_facts
from tools import list_open_tasks, recall_episodes, recall_facts
from tools.sessions import format_history, load_recent


def _lookup(memory_type: str, state: dict, deps):
    user_id, message = state["user_id"], state["message"]
    if memory_type == "short_term":
        return load_recent(user_id, deps)
    if memory_type == "long_term":
        return recall_facts(user_id, message, deps)
    if memory_type == "episodic":
        return recall_episodes(user_id, message, deps)
    if memory_type == "tasks":
        return list_open_tasks(user_id, deps)
    raise ValueError(memory_type)


def run(state: dict, deps) -> dict:
    maybe_fail("fetch_memory", state)
    memory = {}
    for memory_type in state["route"]["memory"]:
        try:
            if memory_type == "long_term":
                maybe_fail("memory_lambda", state)
            items = _lookup(memory_type, state, deps)
            memory[memory_type] = {"status": "hit" if items else "miss", "items": items}
        except Exception as exc:  # noqa: BLE001 - a memory failure degrades, it never crashes the chat
            memory[memory_type] = {"status": "unavailable", "items": [], "error": type(exc).__name__}
    state["memory"] = memory
    return state


def memory_context(memory: dict) -> str:
    """Render fetched memory for the prompt, saying explicitly what is missing."""
    sections = []
    renderers = {
        "short_term": ("RECENT CONVERSATION", format_history),
        "long_term": ("LONG-TERM FACTS", format_facts),
        "episodic": ("PAST ACTION OUTCOMES", lambda items: "\n".join(
            f"- [{e.get('saved_at')}] {e.get('action')} -> {e.get('outcome')} "
            f"({'worked' if e.get('success') else 'did not work'})" for e in items)),
        "tasks": ("OPEN TASKS", lambda items: "\n".join(
            f"- task_id={t.get('task_id')} '{t.get('title')}' status={t.get('status')} due={t.get('due_at')}"
            for t in items)),
    }
    for memory_type, (title, render) in renderers.items():
        if memory_type not in memory:
            continue
        entry = memory[memory_type]
        if entry["status"] == "hit":
            body = render(entry["items"])
        elif entry["status"] == "miss":
            body = "no record yet"
        else:
            body = "UNAVAILABLE right now (could not be checked). Do not guess; say you couldn't check it."
        sections.append(f"## {title}\n{body}")
    return "\n\n".join(sections) if sections else "(no memory consulted)"
