"""Long-term facts: save_fact (label + supersede) and recall_facts (reconciled) (ADR-003)."""
import json

from errors import BedrockThrottled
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
    except BedrockThrottled:
        raise
    except Exception:  # noqa: BLE001 - unlabelled save still works; recall's safety net applies
        return {}


def save_fact(user_id: str, text: str, deps) -> dict:
    text = str(text or "").strip()
    if not text:
        return {"saved": False, "error": "text is required"}
    label = _label(user_id, text, deps)
    result = deps.memory.call({"op": "save", "user_id": user_id, "text": text, "label": label})
    return {
        "saved": True,
        "saved_at": result.get("saved_at"),
        "label": label,
        "replaced": [{"text": s["text"], "saved_at": s["saved_at"]} for s in result.get("superseded", [])],
    }


def recall_facts(user_id: str, query: str, deps) -> list[dict]:
    result = deps.memory.call(
        {"op": "recall", "user_id": user_id, "query": str(query or "")[:1000] or "facts",
         "k": deps.settings.recall_max}
    )
    return reconcile(result.get("matches", []))
