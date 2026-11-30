"""Fetch every memory type chosen by the route step. No Claude calls here.

Each result is "hit", "miss" (nothing stored: answer must say "no record yet"),
or "unavailable" (lookup failed: degrade gracefully, never crash).
Existing fact labels and episode keys are included so Claude can reuse them inside
save_fact / store_episode calls without a separate labelling request.
"""
import metrics
from faults import maybe_fail
from reconcile import format_facts
from tools import list_open_tasks
from tools.episodes import recent_episodes
from tools.facts import recall_facts_with_labels
from tools.sessions import format_history, load_recent


def _lookup(memory_type: str, state: dict, deps) -> tuple[list, dict]:
    user_id, message = state["user_id"], state["message"]
    if memory_type == "short_term":
        return load_recent(user_id, deps), {}
    if memory_type == "long_term":
        maybe_fail("memory_lambda", state)
        facts, labels = recall_facts_with_labels(user_id, message, deps)
        return facts, {"labels": labels}
    if memory_type == "episodic":
        items, keys = recent_episodes(user_id, deps)
        return items, {"keys": keys}
    if memory_type == "tasks":
        return list_open_tasks(user_id, deps), {}
    raise ValueError(memory_type)


def run(state: dict, deps) -> dict:
    maybe_fail("fetch_memory", state)
    memory = {}
    for memory_type in state["route"]["memory"]:
        try:
            items, extra = _lookup(memory_type, state, deps)
            memory[memory_type] = {"status": "hit" if items else "miss", "items": items, **extra}
        except Exception as exc:  # noqa: BLE001 - a memory failure degrades, it never crashes the chat
            memory[memory_type] = {"status": "unavailable", "items": [], "error": type(exc).__name__}
        status = memory[memory_type]["status"]
        if status != "hit":
            metrics.emit("MemoryMiss" if status == "miss" else "MemoryUnavailable")
    state["memory"] = memory
    return state


def _episodes(items: list[dict]) -> str:
    return "\n".join(
        f"- [{e.get('saved_at')}] key={e.get('action_key')} {e.get('action')} -> {e.get('outcome')} "
        f"({'worked' if e.get('success') else 'did not work'})" for e in items
    )


def _tasks(items: list[dict]) -> str:
    return "\n".join(
        f"- task_id={t.get('task_id')} '{t.get('title')}' status={t.get('status')} due={t.get('due_at')}"
        for t in items
    )


def memory_context(memory: dict) -> str:
    """Render fetched memory for the prompt, saying explicitly what is missing."""
    renderers = {
        "short_term": ("RECENT CONVERSATION", format_history),
        "long_term": ("LONG-TERM FACTS", format_facts),
        "episodic": ("PAST ACTION OUTCOMES (most recent)", _episodes),
        "tasks": ("OPEN TASKS", _tasks),
    }
    sections = []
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
        if entry.get("labels"):
            body += "\nExisting fact labels (reuse in save_fact): " + ", ".join(
                f"{lab['subject']}/{lab['attribute']}" for lab in entry["labels"])
        if entry.get("keys"):
            body += "\nExisting action keys (reuse in store_episode/recall_episodes): " + ", ".join(entry["keys"])
        sections.append(f"## {title}\n{body}")
    return "\n\n".join(sections) if sections else "(no memory consulted)"
