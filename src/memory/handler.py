"""Memory Lambda: ChromaDB on EFS, single copy (ADR-001).

Events:
  {"op": "save",   "user_id": "u1", "text": "Ravi moved to Mumbai", "metadata": {...}}
  {"op": "recall", "user_id": "u1", "query": "Where is Ravi?", "k": 5}
  {"op": "count"}

Walking skeleton: save/recall as in the spike. Labels and supersede logic arrive in build step 2 (ADR-003).
"""
import os
import time
import uuid
from datetime import UTC, datetime

import chromadb
from chromadb.config import Settings
from embedding import get_embedding_function

MAX_TEXT = 1000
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


def _bad(message):
    return {"ok": False, "error": message}


def _save(event, collection):
    text = str(event.get("text", "")).strip()
    if not text or len(text) > MAX_TEXT:
        return _bad(f"text must be 1-{MAX_TEXT} characters")
    saved_at = datetime.now(UTC).isoformat(timespec="milliseconds")
    fact_id = str(uuid.uuid4())
    metadata = {k: v for k, v in (event.get("metadata") or {}).items() if isinstance(v, (str, int, float, bool))}
    metadata.update({"user_id": event["user_id"], "saved_at": saved_at, "status": "active"})
    collection.add(ids=[fact_id], documents=[text], metadatas=[metadata])
    return {"ok": True, "result": {"id": fact_id, "saved_at": saved_at}}


def _recall(event, collection):
    query = str(event.get("query", "")).strip()
    if not query or len(query) > MAX_TEXT:
        return _bad(f"query must be 1-{MAX_TEXT} characters")
    k = max(1, min(int(event.get("k", RECALL_MAX)), RECALL_MAX))
    found = collection.query(query_texts=[query], n_results=k, where={"user_id": event["user_id"]})
    matches = [
        {"id": fid, "text": doc, "metadata": meta, "distance": round(dist, 4)}
        for fid, doc, meta, dist in zip(
            found["ids"][0], found["documents"][0], found["metadatas"][0], found["distances"][0]
        )
    ]
    matches.sort(key=lambda m: m["metadata"].get("saved_at", ""), reverse=True)
    return {"ok": True, "result": {"matches": matches}}


def handler(event, _context):
    started = time.perf_counter()
    op = event.get("op")
    if op in ("save", "recall") and not str(event.get("user_id", "")).strip():
        return _bad("user_id is required")
    try:
        collection = _get_collection()
        if op == "save":
            body = _save(event, collection)
        elif op == "recall":
            body = _recall(event, collection)
        elif op == "count":
            body = {"ok": True, "result": {"count": collection.count()}}
        else:
            body = _bad("op must be save, recall or count")
    except Exception as exc:  # noqa: BLE001 - never crash; reset the broken client and report
        _reset()
        body = _bad(f"{type(exc).__name__}: {exc}"[:300])
    body["handler_ms"] = round((time.perf_counter() - started) * 1000)
    return body
