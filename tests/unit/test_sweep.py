"""Follow-up sweep and frequency cap (ADR-004, Gate 2): claim first, one digest per user, no nagging."""
import threading
from datetime import UTC, datetime, timedelta

import followups
import pytest
from workflow import run_sweep


class FakeSes:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail
        self.lock = threading.Lock()

    def send_email(self, **kwargs):
        if self.fail:
            raise RuntimeError("ses down")
        with self.lock:
            self.sent.append(kwargs)
        return {"MessageId": f"m{len(self.sent)}"}


@pytest.fixture
def ses(deps):
    deps.ses = FakeSes()
    return deps.ses


def put_task(deps, user="siva", task_id="t1", status="open", due="2026-01-01", **extra):
    item = {"user_id": user, "task_id": task_id, "title": f"Task {task_id}", "status": status, "due_at": due,
            "followup_count": 0, **extra}
    deps.ddb.Table(deps.settings.tasks_table).put_item(Item=item)


def get_task(deps, user="siva", task_id="t1"):
    return deps.ddb.Table(deps.settings.tasks_table).get_item(Key={"user_id": user, "task_id": task_id})["Item"]


def age_last_followup(deps, days=2, user="siva", task_id="t1"):
    old = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="milliseconds")
    deps.ddb.Table(deps.settings.tasks_table).update_item(
        Key={"user_id": user, "task_id": task_id},
        UpdateExpression="SET last_followup_at = :t", ExpressionAttributeValues={":t": old})


def test_due_open_and_blocked_tasks_only(deps, ses):
    put_task(deps, task_id="due")
    put_task(deps, task_id="blocked", status="blocked")
    put_task(deps, task_id="future", due="2999-01-01")
    put_task(deps, task_id="done", status="done")
    ids = sorted(t["task_id"] for t in followups.list_due_tasks({}, deps)["tasks"])
    assert ids == ["blocked", "due"]


def test_user_filter(deps, ses):
    put_task(deps, user="a")
    put_task(deps, user="b")
    assert [t["user_id"] for t in followups.list_due_tasks({"user_ids": ["a"]}, deps)["tasks"]] == ["a"]


def test_second_sweep_inside_window_sends_nothing(deps, ses):
    put_task(deps)
    first = run_sweep({}, deps)
    second = run_sweep({}, deps)
    assert first["emails_sent"] == 1 and first["claimed"] == 1
    assert second["emails_sent"] == 0 and second["skipped_window"] == 1
    assert len(ses.sent) == 1
    assert get_task(deps)["followup_count"] == 1


def test_total_cap_stops_followups_forever(deps, ses):
    put_task(deps)
    for _ in range(3):
        run_sweep({}, deps)
        age_last_followup(deps)  # simulate a day passing
    fourth = run_sweep({}, deps)
    assert len(ses.sent) == 3
    assert fourth["skipped_total_cap"] == 1 and fourth["emails_sent"] == 0
    assert get_task(deps)["followup_count"] == 3


def test_concurrent_claims_only_one_wins(deps, ses):
    put_task(deps)
    task = followups.list_due_tasks({}, deps)["tasks"][0]
    results = []
    threads = [threading.Thread(target=lambda: results.append(followups.claim_task(task, deps))) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(r["claimed"] for r in results) == 1
    assert get_task(deps)["followup_count"] == 1


def test_one_digest_per_user(deps, ses):
    put_task(deps, task_id="t1")
    put_task(deps, task_id="t2")
    put_task(deps, user="other", task_id="t3")
    summary = run_sweep({}, deps)
    assert summary["claimed"] == 3 and summary["emails_sent"] == 2
    subjects = sorted(m["Content"]["Simple"]["Subject"]["Data"] for m in ses.sent)
    assert subjects == ["Follow-up: 1 open task(s) for other", "Follow-up: 2 open task(s) for siva"]
    assert all(m["Destination"]["ToAddresses"] == [deps.settings.sender_email] for m in ses.sent)


def test_completed_task_is_not_followed_up(deps, ses):
    put_task(deps)
    run_sweep({}, deps)
    deps.ddb.Table(deps.settings.tasks_table).update_item(
        Key={"user_id": "siva", "task_id": "t1"}, UpdateExpression="SET #s = :d",
        ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":d": "done"})
    age_last_followup(deps)
    assert run_sweep({}, deps)["due"] == 0
    assert len(ses.sent) == 1


def test_failed_send_is_logged_and_not_resent_inside_window(deps):
    deps.ses = FakeSes(fail=True)
    put_task(deps)
    first = run_sweep({}, deps)
    deps.ses.fail = False
    second = run_sweep({}, deps)
    assert first["emails_failed"] == 1
    assert second["emails_sent"] == 0 and second["skipped_window"] == 1  # errs toward not nagging


def test_every_decision_is_audited(deps, ses):
    put_task(deps)
    run_sweep({}, deps)
    run_sweep({}, deps)
    items = deps.ddb.Table(deps.settings.audit_table).scan()["Items"]
    claims = sorted((i["claimed"], i["reason"]) for i in items if i["kind"] == "followup_claim")
    assert claims == [(False, "window"), (True, "claimed")]
    assert sum(1 for i in items if i["kind"] == "followup_email" and i["sent"]) == 1
    assert sum(1 for i in items if i["kind"] == "sweep") == 2
