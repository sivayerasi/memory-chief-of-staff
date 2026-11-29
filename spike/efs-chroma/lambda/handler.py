"""Memory Lambda for the spike: save and recall facts in ChromaDB on EFS.

Event shapes:
  {"op": "save",   "user_id": "u1", "text": "Ravi moved to Mumbai"}
  {"op": "recall", "user_id": "u1", "query": "Where is Ravi?", "k": 3}
  {"op": "count"}
"""
import time

_INIT_START = time.perf_counter()

import os  # noqa: E402
import uuid  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

import chromadb  # noqa: E402
from chromadb.config import Settings  # noqa: E402

from embedding import get_embedding_function  # noqa: E402

_IMPORT_MS = round((time.perf_counter() - _INIT_START) * 1000)
_cold = True
_collection = None

MAX_TEXT = 1000
MAX_K = 5


def _get_collection():
    global _collection
    if _collection is None:
        client = chromadb.PersistentClient(
            path=os.environ["CHROMA_PATH"],
            settings=Settings(anonymized_telemetry=False),
        )
        _collection = client.get_or_create_collection(
            "facts", embedding_function=get_embedding_function()
        )
    return _collection


def _bad(message):
    return {"ok": False, "error": message}


def handler(event, _context):
    global _cold
    cold, _cold = _cold, False
    started = time.perf_counter()

    op = event.get("op")
    user_id = str(event.get("user_id", "")).strip()

    if op in ("save", "recall") and not user_id:
        return _bad("user_id is required")

    collection = _get_collection()

    if op == "save":
        text = str(event.get("text", "")).strip()
        if not text or len(text) > MAX_TEXT:
            return _bad(f"text must be 1-{MAX_TEXT} characters")
        saved_at = datetime.now(timezone.utc).isoformat()
        fact_id = str(uuid.uuid4())
        collection.add(
            ids=[fact_id],
            documents=[text],
            metadatas=[{"user_id": user_id, "saved_at": saved_at}],
        )
        result = {"id": fact_id, "saved_at": saved_at}

    elif op == "recall":
        query = str(event.get("query", "")).strip()
        if not query or len(query) > MAX_TEXT:
            return _bad(f"query must be 1-{MAX_TEXT} characters")
        k = max(1, min(int(event.get("k", 3)), MAX_K))
        found = collection.query(
            query_texts=[query], n_results=k, where={"user_id": user_id}
        )
        matches = [
            {"text": doc, "saved_at": meta["saved_at"], "distance": round(dist, 4)}
            for doc, meta, dist in zip(
                found["documents"][0], found["metadatas"][0], found["distances"][0]
            )
        ]
        # Newest first: a preview of the "fresher fact wins" rule.
        matches.sort(key=lambda m: m["saved_at"], reverse=True)
        result = {"matches": matches} if matches else {"matches": [], "note": "no record yet"}

    elif op == "count":
        result = {"count": collection.count()}

    else:
        return _bad("op must be save, recall or count")

    return {
        "ok": True,
        "op": op,
        "cold_start": cold,
        "import_ms": _IMPORT_MS if cold else 0,
        "handler_ms": round((time.perf_counter() - started) * 1000),
        "result": result,
    }
