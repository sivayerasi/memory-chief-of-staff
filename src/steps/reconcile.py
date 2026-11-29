"""Fresher-fact reconciliation at recall time (ADR-003). Pure functions, no AWS.

Layer 1: facts labelled with the same (subject, attribute) form one group; the newest
         `saved_at` is the current value and older ones become `changed_from` notes.
Layer 2 (safety net): groups for the same subject whose attributes look like the same
         thing (e.g. "location" vs "office_city") are flagged `possible_conflict` and
         ordered newest first, so the newer one is preferred even if labels drifted.
"""
from collections import defaultdict

# Attribute words that usually describe the same thing.
SYNONYMS = {
    "place": {"location", "city", "office", "based", "lives", "address", "home", "town", "place", "base"},
    "role": {"role", "title", "job", "position", "designation"},
    "manager": {"manager", "boss", "reports", "lead", "supervisor"},
    "contact": {"email", "phone", "mobile", "number", "contact"},
    "time": {"time", "slot", "schedule", "hours", "availability", "meeting", "meetings"},
}


def _concepts(attribute: str) -> set[str]:
    tokens = {t for t in attribute.split("_") if t}
    found = {name for name, words in SYNONYMS.items() if tokens & words}
    return found or tokens


def _sort_key(match: dict):
    meta = match.get("metadata") or {}
    return (meta.get("saved_at", ""), match.get("id", ""))


def reconcile(matches: list[dict]) -> list[dict]:
    """Turn raw memory matches into facts with one current value per topic."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    facts = []
    for m in matches:
        meta = m.get("metadata") or {}
        subject, attribute = meta.get("subject", ""), meta.get("attribute", "")
        if subject and attribute:
            groups[(subject, attribute)].append(m)
        else:
            facts.append(_fact(None, None, [m]))

    for (subject, attribute), items in groups.items():
        facts.append(_fact(subject, attribute, items))

    # Layer 2: same subject, attributes that mean the same thing, both current.
    by_subject = defaultdict(list)
    for fact in facts:
        if fact["subject"]:
            by_subject[fact["subject"]].append(fact)
    for same_subject in by_subject.values():
        for i, a in enumerate(same_subject):
            for b in same_subject[i + 1:]:
                if _concepts(a["attribute"]) & _concepts(b["attribute"]):
                    newer, older = (a, b) if a["saved_at"] >= b["saved_at"] else (b, a)
                    newer["possible_conflict_with"].append(older["current"])
                    older["superseded_hint"] = newer["current"]

    facts.sort(key=lambda f: f["saved_at"], reverse=True)
    return facts


def _fact(subject, attribute, items: list[dict]) -> dict:
    items = sorted(items, key=_sort_key, reverse=True)
    current, older = items[0], items[1:]
    meta = current.get("metadata") or {}
    changed_from = [
        {"text": o["text"], "value": (o.get("metadata") or {}).get("value", ""),
         "saved_at": (o.get("metadata") or {}).get("saved_at", "")}
        for o in older
    ]
    if not changed_from and meta.get("previous_value"):
        changed_from.append(
            {"text": "", "value": meta["previous_value"], "saved_at": meta.get("previous_saved_at", "")}
        )
    return {
        "subject": subject,
        "attribute": attribute,
        "current": current["text"],
        "value": meta.get("value", ""),
        "saved_at": meta.get("saved_at", ""),
        "changed_from": changed_from,
        "possible_conflict_with": [],
        "superseded_hint": None,
    }


def format_facts(facts: list[dict]) -> str:
    """Render facts for the prompt. The newest value is stated first and marked CURRENT."""
    lines = []
    for f in facts:
        topic = f"{f['subject']} / {f['attribute']}: " if f["subject"] else ""
        line = f"- {topic}CURRENT: {f['current']} (saved {f['saved_at']})"
        if f["changed_from"]:
            olds = "; ".join(
                f"{c['text'] or c['value']} (saved {c['saved_at']})" for c in f["changed_from"]
            )
            line += f". CHANGED FROM: {olds}. Use the CURRENT value and mention the change."
        if f["possible_conflict_with"]:
            line += (f". Possibly replaces older: {'; '.join(f['possible_conflict_with'])}. "
                     "If they describe the same thing, the CURRENT one is newer and wins.")
        if f["superseded_hint"]:
            line += f". Older than: {f['superseded_hint']}"
        lines.append(line)
    return "\n".join(lines)
