"""Smoke test against a deployed stack. Skipped unless CHIEF_URL is set.

Run:  CHIEF_URL=https://<cloudfront-domain> .venv/bin/pytest tests/integration -q
"""
import json
import os
import urllib.request

import pytest

URL = os.environ.get("CHIEF_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not URL, reason="CHIEF_URL not set")


def _post(path, body):
    req = urllib.request.Request(
        URL + path, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=35) as resp:
        return json.loads(resp.read())


def test_chat_round_trip():
    data = _post("/api/chat", {"user_id": "smoke-test", "message": "Hello, what can you help me with?"})
    assert data["status"] == "SUCCEEDED"
    out = json.loads(data["output"])
    assert out["reply"]
    assert out["memory_used"]


def test_tasks_endpoint():
    with urllib.request.urlopen(URL + "/api/tasks?user_id=smoke-test", timeout=15) as resp:
        body = json.loads(resp.read())
    assert body["user_id"] == "smoke-test"
    assert isinstance(body["tasks"], list)
