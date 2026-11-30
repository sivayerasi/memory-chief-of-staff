"""Gate 2 / R3 / R4: proactive follow-ups respect the frequency cap (no nagging), on the live stack.

Runs the real sweep state machine, limited to test users (`user_ids` input), and sends real
emails to the verified demo address (about 4 per run).
  1. Two sweeps started at the same moment -> exactly 1 follow-up for the task.
  2. Another sweep inside the cap window    -> 0 follow-ups ("window").
  3. After FOLLOWUP_MAX_TOTAL (3) follow-ups -> no more, ever ("total_cap").
Time passing is simulated by moving `last_followup_at` back 2 days (no special test mode).
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import boto3
import pytest
from boto3.dynamodb.conditions import Key
from live import REGION, URL, Evidence, new_user

SWEEP_ARN = os.environ.get("SWEEP_ARN", "")
TASKS_TABLE = os.environ.get("TASKS_TABLE", "siva-cos-tasks")
AUDIT_TABLE = os.environ.get("AUDIT_TABLE", "siva-cos-audit")
pytestmark = pytest.mark.skipif(not (URL and SWEEP_ARN), reason="CHIEF_URL / SWEEP_ARN not set")

sfn = boto3.client("stepfunctions", region_name=REGION)
ddb = boto3.resource("dynamodb", region_name=REGION)


def iso(dt):
    return dt.isoformat(timespec="milliseconds")


def put_due_task(user_id: str, title: str) -> str:
    task_id = f"cap{int(time.time() * 1000) % 10**8}"
    ddb.Table(TASKS_TABLE).put_item(Item={
        "user_id": user_id, "task_id": task_id, "title": title, "status": "open",
        "due_at": (datetime.now(UTC) - timedelta(days=1)).date().isoformat(), "followup_count": 0,
        "created_at": iso(datetime.now(UTC)),
    })
    return task_id


def task(user_id, task_id):
    return ddb.Table(TASKS_TABLE).get_item(Key={"user_id": user_id, "task_id": task_id})["Item"]


def age_last_followup(user_id, task_id, days=2):
    ddb.Table(TASKS_TABLE).update_item(
        Key={"user_id": user_id, "task_id": task_id},
        UpdateExpression="SET last_followup_at = :t",
        ExpressionAttributeValues={":t": iso(datetime.now(UTC) - timedelta(days=days))},
    )


def run_sweep(user_id: str) -> dict:
    arn = sfn.start_execution(stateMachineArn=SWEEP_ARN, input=json.dumps({"user_ids": [user_id]}))["executionArn"]
    for _ in range(120):
        desc = sfn.describe_execution(executionArn=arn)
        if desc["status"] != "RUNNING":
            assert desc["status"] == "SUCCEEDED", desc
            return json.loads(desc["output"])
        time.sleep(1)
    raise TimeoutError(arn)


def emails_sent(user_id: str) -> list[dict]:
    items = ddb.Table(AUDIT_TABLE).query(KeyConditionExpression=Key("user_id").eq(user_id))["Items"]
    return [i for i in items if i.get("kind") == "followup_email" and i.get("sent")]


def claims(user_id: str) -> list[tuple]:
    items = ddb.Table(AUDIT_TABLE).query(KeyConditionExpression=Key("user_id").eq(user_id))["Items"]
    return sorted((i["sk"][:23], i["claimed"], i["reason"]) for i in items if i.get("kind") == "followup_claim")


@pytest.fixture(scope="module")
def evidence():
    ev = Evidence("gate2-followup-cap")
    yield ev
    print(f"\nevidence written: {ev.write()}")


@pytest.fixture(scope="module")
def window_user():
    user = new_user("cap-window")
    return user, put_due_task(user, "Book the Delhi hotel")


def test_concurrent_sweeps_send_one_followup(window_user, evidence):
    user, task_id = window_user
    with ThreadPoolExecutor(2) as pool:
        outputs = list(pool.map(lambda _: run_sweep(user), range(2)))

    checks = {
        "exactly_one_claim_won": sum(o["claimed"] for o in outputs) == 1,
        "exactly_one_email": sum(o["emails_sent"] for o in outputs) == 1 and len(emails_sent(user)) == 1,
        "loser_skipped_by_window": sum(o["skipped_window"] for o in outputs) == 1,
        "followup_count_is_1": task(user, task_id)["followup_count"] == 1,
    }
    evidence.records.append({"scenario": "two_concurrent_sweeps", "user_id": user, "sweep_outputs": outputs,
                             "claims_audit": claims(user), "checks": checks})
    assert all(checks.values()), checks


def test_second_sweep_inside_window_is_capped(window_user, evidence):
    user, task_id = window_user
    out = run_sweep(user)
    checks = {
        "no_email": out["emails_sent"] == 0 and len(emails_sent(user)) == 1,
        "skipped_window": out["skipped_window"] == 1,
        "followup_count_still_1": task(user, task_id)["followup_count"] == 1,
    }
    evidence.records.append({"scenario": "sweep_inside_window", "user_id": user, "sweep_outputs": [out],
                             "claims_audit": claims(user), "checks": checks})
    assert all(checks.values()), checks


def test_total_cap_stops_followups(evidence):
    user = new_user("cap-total")
    task_id = put_due_task(user, "Send the budget to Ravi")
    outputs = []
    for _ in range(3):
        outputs.append(run_sweep(user))
        age_last_followup(user, task_id)  # simulate 2 days passing
    outputs.append(run_sweep(user))

    checks = {
        "three_emails_then_stop": [o["emails_sent"] for o in outputs] == [1, 1, 1, 0],
        "fourth_skipped_total_cap": outputs[-1]["skipped_total_cap"] == 1,
        "audit_shows_three_emails": len(emails_sent(user)) == 3,
        "followup_count_is_3": task(user, task_id)["followup_count"] == 3,
    }
    evidence.records.append({"scenario": "total_cap", "user_id": user, "sweep_outputs": outputs,
                             "claims_audit": claims(user), "checks": checks})
    assert all(checks.values()), checks
