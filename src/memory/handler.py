"""Memory Lambda: ChromaDB on EFS, single copy (ADR-001, ADR-003).

Events:
  {"op": "save",   "user_id": "u1", "text": "Ravi moved to Mumbai",
   "label": {"subject": "ravi", "attribute": "location", "value": "Mumbai"}}
  {"op": "recall", "user_id": "u1", "query": "Where is Ravi?", "k": 5}
  {"op": "labels", "user_id": "u1"}
  {"op": "count"}

Facts are never deleted. Saving a labelled fact marks every *active* fact with the same
user + subject + attribute as superseded (with a link to the new fact).
"""
import os
import re
import time
import uuid
from datetime import UTC, datetime

import chromadb
from chromadb.config import Settings
from embedding import get_embedding_function

MAX_TEXT = 1000
MAX_LABEL = 60
MAX_LABELS_RETURNED = 50
RECALL_MAX = int(os.environ.get("RECALL_MAX", "5"))

_collection = None


def _get_collection():
    global _collection
    if _collection is None:
        client = chromadb.PersistentClient(
            path=os.environ["CHROMA_PATH"], settings=Settings(anonymized_telemetry=False)
        )
        _collection = client.get_or_create_collection("facts", embedding_function=get_embedding_function())
    return _collection


def _reset():
    """A Chroma client that hit an error stays broken (Explore 002), so rebuild it next call."""
    global _collection
    _collection = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def norm_label(value) -> str:
    """'Office City ' -> 'office_city'. Same normalisation on every save keeps labels comparable."""
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    return text[:MAX_LABEL]


def _where(user_id: str, **equals) -> dict:
    conditions = [{"user_id": user_id}] + [{k: v} for k, v in equals.items()]
    return conditions[0] if len(conditions) == 1 else {"$and": conditions}


def _bad(message):
    return {"ok": False, "error": message}


def _save(event, collection):
    text = str(event.get("text", "")).strip()
    if not text or len(text) > MAX_TEXT:
        return _bad(f"text must be 1-{MAX_TEXT} characters")
    user_id = event["user_id"]
    label = event.get("label") or {}
    subject, attribute = norm_label(label.get("subject")), norm_label(label.get("attribute"))
    value = str(label.get("value") or "").strip()[:300]

    saved_at = _now()
    new_id = str(uuid.uuid4())
    superseded = []
    if subject and attribute:
        existing = collection.get(
            where=_where(user_id, subject=subject, attribute=attribute, status="active"),
            include=["metadatas", "documents"],
        )
        for fact_id, meta, doc in zip(existing["ids"], existing["metadatas"], existing["documents"]):
            updated = dict(meta)
            updated.update(status="superseded", superseded_by=new_id, superseded_at=saved_at)
            collection.update(ids=[fact_id], metadatas=[updated])
            superseded.append(
                {"id": fact_id, "text": doc, "value": meta.get("value", ""), "saved_at": meta.get("saved_at", "")}
            )

    metadata = {
        "user_id": user_id,
        "saved_at": saved_at,
        "status": "active",
        "subject": subject,
        "attribute": attribute,
        "value": value,
    }
    if superseded:
        latest = max(superseded, key=lambda s: s["saved_at"])
        metadata.update(previous_value=latest["value"] or latest["text"], previous_saved_at=latest["saved_at"])
    collection.add(ids=[new_id], documents=[text], metadatas=[metadata])
    return {"ok": True, "result": {"id": new_id, "saved_at": saved_at, "superseded": superseded}}


def _recall(event, collection):
    query = str(event.get("query", "")).strip()
    if not query or len(query) > MAX_TEXT:
        return _bad(f"query must be 1-{MAX_TEXT} characters")
    user_id = event["user_id"]
    k = max(1, min(int(event.get("k", RECALL_MAX)), RECALL_MAX))
    found = collection.query(query_texts=[query], n_results=k, where=_where(user_id))
    matches = [
        {"id": fid, "text": doc, "metadata": meta, "distance": round(dist, 4), "via": "search"}
        for fid, doc, meta, dist in zip(
            found["ids"][0], found["documents"][0], found["metadatas"][0], found["distances"][0]
        )
    ]

    # A stale fact can outrank its replacement in semantic search. Always bring the replacement
    # along (bounded by k), so the fresher fact is never missing from the answer context.
    have = {m["id"] for m in matches}
    successors = []
    for m in matches:
        nxt = m["metadata"].get("superseded_by")
        if nxt and nxt not in have and nxt not in successors:
            successors.append(nxt)
    while successors:
        got = collection.get(ids=successors[:k], include=["metadatas", "documents"])
        successors = []
        for fid, doc, meta in zip(got["ids"], got["documents"], got["metadatas"]):
            if fid in have or meta.get("user_id") != user_id:
                continue
            have.add(fid)
            matches.append({"id": fid, "text": doc, "metadata": meta, "distance": None, "via": "successor"})
            nxt = meta.get("superseded_by")
            if nxt and nxt not in have:
                successors.append(nxt)

    matches.sort(key=lambda m: m["metadata"].get("saved_at", ""), reverse=True)
    result = {"matches": matches}
    if event.get("include_labels"):
        result["labels"] = _labels(event, collection)["result"]["labels"]
    return {"ok": True, "result": result}


def _labels(event, collection):
    got = collection.get(where=_where(event["user_id"], status="active"), include=["metadatas"], limit=500)
    pairs = sorted({(m.get("subject", ""), m.get("attribute", "")) for m in got["metadatas"]} - {("", "")})
    return {
        "ok": True,
        "result": {"labels": [{"subject": s, "attribute": a} for s, a in pairs][:MAX_LABELS_RETURNED]},
    }


def handler(event, _context):
    started = time.perf_counter()
    op = event.get("op")
    if op in ("save", "recall", "labels") and not str(event.get("user_id", "")).strip():
        return _bad("user_id is required")
    try:
        collection = _get_collection()
        if op == "save":
            body = _save(event, collection)
        elif op == "recall":
            body = _recall(event, collection)
        elif op == "labels":
            body = _labels(event, collection)
        elif op == "count":
            body = {"ok": True, "result": {"count": collection.count()}}
        else:
            body = _bad("op must be save, recall, labels or count")
    except Exception as exc:  # noqa: BLE001 - never crash; reset the broken client and report
        _reset()
        body = _bad(f"{type(exc).__name__}: {exc}"[:300])
    body["handler_ms"] = round((time.perf_counter() - started) * 1000)
    return body
