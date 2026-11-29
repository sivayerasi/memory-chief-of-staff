"""Long-term facts: save_fact (label + supersede) and recall_facts (reconciled) (ADR-003).

Labels (subject / attribute / value) normally come from Claude inside the save_fact call,
using the existing labels shown in MEMORY. Only if they're missing is a separate
labelling call made (one extra Claude request; the account allows 10/minute).
"""
import json

from reconcile import reconcile
from util import load_prompt

LABEL_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string", "description": "Who or what the fact is about, e.g. 'ravi', 'me'."},
        "attribute": {"type": "string", "description": "Which property, e.g. 'location', 'manager'."},
        "value": {"type": "string", "description": "The value, e.g. 'Mumbai'."},
    },
    "required": ["subject", "attribute", "value"],
}


def _label(user_id: str, text: str, deps) -> dict:
    existing = deps.memory.call({"op": "labels", "user_id": user_id}).get("labels", [])
    prompt = load_prompt("label_fact.md") + "\n\nExisting labels for this user (reuse when the meaning matches):\n"
    prompt += json.dumps(existing) if existing else "(none yet)"
    try:
        return deps.bedrock.forced_tool(prompt, text, "label_fact", "Label a fact.", LABEL_SCHEMA)
    except Exception:  # noqa: BLE001 - incl. throttling: unlabelled save still works; recall's safety net applies
        return {}


def save_fact(user_id: str, text: str, deps, subject=None, attribute=None, value=None) -> dict:
    text = str(text or "").strip()
    if not text:
        return {"saved": False, "error": "text is required"}
    if str(subject or "").strip() and str(attribute or "").strip():
        label, labelled_by = {"subject": subject, "attribute": attribute, "value": value or ""}, "inline"
    else:
        label, labelled_by = _label(user_id, text, deps), "separate_call"
    result = deps.memory.call({"op": "save", "user_id": user_id, "text": text, "label": label})
    return {
        "saved": True,
        "saved_at": result.get("saved_at"),
        "label": label,
        "labelled_by": labelled_by,
        "replaced": [{"text": s["text"], "saved_at": s["saved_at"]} for s in result.get("superseded", [])],
    }


def recall_facts_with_labels(user_id: str, query: str, deps) -> tuple[list[dict], list[dict]]:
    result = deps.memory.call(
        {"op": "recall", "user_id": user_id, "query": str(query or "")[:1000] or "facts",
         "k": deps.settings.recall_max, "include_labels": True}
    )
    return reconcile(result.get("matches", [])), result.get("labels", [])


def recall_facts(user_id: str, query: str, deps) -> list[dict]:
    return recall_facts_with_labels(user_id, query, deps)[0]
