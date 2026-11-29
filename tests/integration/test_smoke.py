"""Smoke test against a deployed stack. Skipped unless CHIEF_URL is set.

Run:  CHIEF_URL=https://<cloudfront-domain> .venv/bin/pytest tests/integration -q
"""
import json
import os
import ssl
import urllib.request

import certifi
import pytest

URL = os.environ.get("CHIEF_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not URL, reason="CHIEF_URL not set")
# python.org macOS builds ship without a CA bundle; use certifi's (verification stays on).
TLS = ssl.create_default_context(cafile=certifi.where())


def _post(path, body):
    req = urllib.request.Request(
        URL + path, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=35, context=TLS) as resp:
        return json.loads(resp.read())


def test_chat_round_trip():
    data = _post("/api/chat", {"user_id": "smoke-test", "message": "Hello, what can you help me with?"})
    assert data["status"] == "SUCCEEDED"
    out = json.loads(data["output"])
    assert out["reply"]
    assert out["memory_used"]


def test_tasks_endpoint():
    with urllib.request.urlopen(URL + "/api/tasks?user_id=smoke-test", timeout=15, context=TLS) as resp:
        body = json.loads(resp.read())
    assert body["user_id"] == "smoke-test"
    assert isinstance(body["tasks"], list)
