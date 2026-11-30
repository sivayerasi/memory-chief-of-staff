"""Helpers for tests against the deployed stack. Requires CHIEF_URL; audit checks also need AWS creds."""
import json
import os
import ssl
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

import boto3
import certifi
from boto3.dynamodb.conditions import Key
from botocore.config import Config

URL = os.environ.get("CHIEF_URL", "").rstrip("/")
REGION = os.environ.get("AWS_REGION", "us-east-1")
AUDIT_TABLE = os.environ.get("AUDIT_TABLE", "siva-cos-audit")
EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "evidence"
# python.org macOS builds ship without a CA bundle; use certifi's (verification stays on).
TLS = ssl.create_default_context(cafile=certifi.where())
# The account allows 10 Claude requests/minute and each message uses 2-4, so pace messages.
PACE_SECONDS = float(os.environ.get("GATE2_PACE_SECONDS", "20"))
_last_sent = [0.0]


def new_user(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


def chat(user_id: str, message: str, **extra) -> dict:
    wait = _last_sent[0] + PACE_SECONDS - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_sent[0] = time.monotonic()
    started = time.perf_counter()
    req = urllib.request.Request(
        URL + "/api/chat",
        data=json.dumps({"user_id": user_id, "message": message, **extra}).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=40, context=TLS) as resp:
            out = json.loads(resp.read())
    except urllib.error.HTTPError as err:       # 400 = invalid input: the body is the friendly reply
        if err.code != 400:
            raise
        out = json.loads(err.read())
    out.setdefault("tools_called", [])
    out.setdefault("memory_used", [])
    out.setdefault("memory_status", {})
    out["seconds"] = round(time.perf_counter() - started, 1)
    out["user"] = message
    return out


def open_tasks(user_id: str) -> list[dict]:
    with urllib.request.urlopen(f"{URL}/api/tasks?user_id={user_id}", timeout=15, context=TLS) as resp:
        return json.loads(resp.read())["tasks"]


def audit(user_id: str) -> list[dict]:
    table = boto3.resource("dynamodb", region_name=REGION).Table(AUDIT_TABLE)
    return table.query(KeyConditionExpression=Key("user_id").eq(user_id))["Items"]


class Evidence:
    """Collects transcripts and writes one JSON file per test session."""

    def __init__(self, name: str):
        self.name = name
        self.records: list[dict] = []

    def add(self, scenario: str, user_id: str, turns: list[dict], checks: dict, audit_items=None):
        self.records.append({
            "scenario": scenario,
            "user_id": user_id,
            "turns": [{k: t.get(k) for k in ("user", "reply", "memory_used", "memory_status", "tools_called",
                                              "turns", "seconds")} for t in turns],
            "checks": checks,
            "audit": [{k: a.get(k) for k in ("message", "memory_types", "memory_status", "tools_called", "guard")}
                      for a in (audit_items or [])],
        })

    def write(self) -> Path:
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        path = EVIDENCE / f"{self.name}-{stamp}.json"
        path.write_text(json.dumps({"url": URL, "records": self.records}, indent=2, default=str))
        return path

def run_sweep_lambda(function_name: str, payload: dict) -> dict:
    """Run the follow-up job by invoking its Lambda; returns the summary it produced (errors are caught inside)."""
    resp = boto3.client("lambda", region_name=REGION, config=Config(read_timeout=330, retries={"max_attempts": 1})).invoke(
        FunctionName=function_name, Payload=json.dumps({"workflow": "sweep", **payload}).encode())
    body = json.loads(resp["Payload"].read())
    assert not resp.get("FunctionError"), body   # an unhandled crash would be a real failure
    return body
