"""Stretch "chaos depth": the invariants hold under failures injected at every step, on the live stack.

Faults are token-gated (Secrets Manager `siva-cos/chaos-token`), so only account users can inject them.
Chat invariant: with Ravi Pune -> Mumbai stored, every reply is Mumbai (with the change note), an honest
"couldn't check", or a degraded reply. Never Pune as current, never mixed, never a crash, always audited.
Sweep invariant: whatever step fails, a task never gets more than one follow-up inside the window,
and every failure is logged.
"""
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta

import boto3
import pytest
from boto3.dynamodb.conditions import Key
from live import REGION, URL, Evidence, audit, chat, new_user

SWEEP_ARN = os.environ.get("SWEEP_ARN", "")
pytestmark = pytest.mark.skipif(not (URL and SWEEP_ARN), reason="CHIEF_URL / SWEEP_ARN not set")

CHAT_FAULTS = ["route", "fetch_memory", "memory_lambda", "agent_turn", "guard", "audit"]
CHANGE_WORDS = re.compile(r"updat|chang|previous|earlier|used to|moved|relocat|instead|no longer|replac", re.IGNORECASE)
HONEST = re.compile(r"couldn't|could not|unable|no record|haven't guessed|not able|try again", re.IGNORECASE)

secrets = boto3.client("secretsmanager", region_name=REGION)
sfn = boto3.client("stepfunctions", region_name=REGION)
ddb = boto3.resource("dynamodb", region_name=REGION)
lam = boto3.client("lambda", region_name=REGION)


@pytest.fixture(scope="module")
def token():
    return secrets.get_secret_value(SecretId="siva-cos/chaos-token")["SecretString"]


@pytest.fixture(scope="module")
def evidence():
    ev = Evidence("chaos")
    yield ev
    print(f"\nevidence written: {ev.write()}")


@pytest.fixture(scope="module")
def ravi_user():
    user = new_user("chaos")
    chat(user, "Ravi's office is in Pune.")
    chat(user, "Update: Ravi moved to Mumbai.")
    return user


def _invariant(reply: str) -> dict:
    text = reply.lower()
    honest = bool(HONEST.search(reply))
    return {
        "no_stale_as_current": ("pune" not in text) or bool(CHANGE_WORDS.search(reply)),
        "not_mixed": not re.search(r"pune\s+or\s+mumbai|mumbai\s+or\s+pune|either", text),
        "fresh_or_honest": ("mumbai" in text) or honest,
    }


def _audited(user: str, request_id: str) -> bool:
    return any(a.get("request_id") == request_id for a in audit(user))


@pytest.mark.parametrize("fault", [None, *CHAT_FAULTS])
def test_chat_invariant_under_fault(fault, ravi_user, token, evidence):
    extra = {"faults": [fault], "chaos_token": token} if fault else {}
    out = chat(ravi_user, "Where is Ravi based?", **extra)
    checks = _invariant(out["reply"])
    checks["audited_even_if_failed"] = _audited(ravi_user, out["request_id"])
    evidence.records.append({"scenario": f"chat fault={fault}", "user_id": ravi_user, "reply": out["reply"],
                             "degraded": bool(out.get("degraded")), "memory_status": out["memory_status"],
                             "checks": checks})
    assert all(checks.values()), (fault, out["reply"], checks)


def test_failed_save_keeps_memory_consistent(ravi_user, token, evidence):
    out = chat(ravi_user, "Ravi moved to Delhi.", faults=["tool:save_fact"], chaos_token=token)
    body = json.loads(lam.invoke(FunctionName="siva-cos-memory", Payload=json.dumps(
        {"op": "recall", "user_id": ravi_user, "query": "Where is Ravi based?", "k": 5}).encode())["Payload"].read())
    active = [m["text"] for m in body["result"]["matches"] if m["metadata"].get("status") == "active"]
    checks = {
        "no_delhi_fact_saved": not any("delhi" in t.lower() for t in active),
        "mumbai_still_current": any("mumbai" in t.lower() for t in active),
        "tool_failure_audited": any(not t.get("ok") for a in audit(ravi_user) if a.get("request_id") == out["request_id"]
                                    for t in a.get("tools_called") or []),
    }
    evidence.records.append({"scenario": "chat fault=tool:save_fact", "user_id": ravi_user, "reply": out["reply"],
                             "active_facts": active, "checks": checks})
    assert all(checks.values()), (out["reply"], active, checks)


# ---------------- sweep ----------------
def _due_task(user: str) -> str:
    task_id = f"chaos{int(time.time() * 1000) % 10**8}"
    ddb.Table("siva-cos-tasks").put_item(Item={
        "user_id": user, "task_id": task_id, "title": "Chaos follow-up task", "status": "open",
        "due_at": (datetime.now(UTC) - timedelta(days=1)).date().isoformat(), "followup_count": 0})
    return task_id


def _sweep(user: str, token: str | None = None, fault: str | None = None) -> dict:
    payload = {"user_ids": [user]}
    if fault:
        payload.update(faults=[fault], chaos_token=token)
    arn = sfn.start_execution(stateMachineArn=SWEEP_ARN, input=json.dumps(payload))["executionArn"]
    while (desc := sfn.describe_execution(executionArn=arn))["status"] == "RUNNING":
        time.sleep(1)
    assert desc["status"] == "SUCCEEDED", desc  # Catch keeps the execution itself green
    return json.loads(desc["output"])


def _emails(user: str) -> int:
    items = ddb.Table("siva-cos-audit").query(KeyConditionExpression=Key("user_id").eq(user))["Items"]
    return sum(1 for i in items if i.get("kind") == "followup_email" and i.get("sent"))


def _sweep_failures_since(start: str) -> list[dict]:
    items = ddb.Table("siva-cos-audit").query(
        KeyConditionExpression=Key("user_id").eq("_system") & Key("sk").gte(start))["Items"]
    return [i for i in items if i.get("kind") == "sweep_failed"]


def test_sweep_invariant_under_faults(token, evidence):
    start = datetime.now(UTC).isoformat(timespec="milliseconds")
    a = new_user("chaos-sweep-a")
    task_a = _due_task(a)
    runs = {f: _sweep(a, token, f) for f in ("claim_task", "list_due_tasks", "send_digest")}
    runs["normal_after"] = _sweep(a)

    b = new_user("chaos-sweep-b")
    _due_task(b)
    runs["b_group_by_user"] = _sweep(b, token, "group_by_user")
    c = new_user("chaos-sweep-c")
    _due_task(c)
    runs["c_audit_sweep"] = _sweep(c, token, "audit_sweep")
    runs["c_normal_after"] = _sweep(c)

    count_a = ddb.Table("siva-cos-tasks").get_item(Key={"user_id": a, "task_id": task_a})["Item"]["followup_count"]
    failures = _sweep_failures_since(start)
    checks = {
        "a_never_emailed_twice": _emails(a) <= 1,
        "a_failed_send_not_retried_in_window": runs["normal_after"]["skipped_window"] == 1 and _emails(a) == 0,
        "a_count_at_most_1": count_a <= 1,
        "b_group_failure_sends_nothing": _emails(b) == 0,
        "c_audit_failure_still_one_email": _emails(c) == 1 and runs["c_normal_after"]["emails_sent"] == 0,
        "every_raised_fault_logged": len(failures) >= 4,  # claim, list, group, audit_sweep
    }
    evidence.records.append({"scenario": "sweep faults at every step", "users": [a, b, c], "runs": runs,
                             "sweep_failed_audit": [{k: f.get(k) for k in ("error", "faults")} for f in failures],
                             "checks": checks})
    assert all(checks.values()), checks
