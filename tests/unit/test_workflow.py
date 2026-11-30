"""Workflow behaviour that Step Functions used to provide, now in code (ADR-018):
one retry on a busy memory Lambda, a time budget, honest replies on failure, logged sweep failures."""
import json

import pytest
import workflow
from common import MemoryBusy
from conftest import end_turn
from test_sweep import FakeSes, get_task, put_task


def audit_items(deps, kind):
    return [i for i in deps.ddb.Table(deps.settings.audit_table).scan()["Items"] if i["kind"] == kind]


# ---------- chat ----------
def test_invalid_input_returns_the_friendly_reply_without_logging(deps):
    out = workflow.run_chat({"user_id": "bad id", "message": "hi"}, deps)
    assert out["invalid"] is True and out["reply"] == workflow.INVALID_REPLY
    assert audit_items(deps, "chat_failed") == [] and audit_items(deps, "chat") == []


def test_busy_memory_is_retried_once_then_succeeds(deps, monkeypatch):
    real = workflow.ACTIONS["fetch_memory"]
    calls = []

    def flaky(state, d):
        calls.append(1)
        if len(calls) == 1:
            state["half_done"] = True        # a failed attempt must not leak into the retry
            raise MemoryBusy("busy")
        assert "half_done" not in state
        return real(state, d)

    monkeypatch.setitem(workflow.ACTIONS, "fetch_memory", flaky)
    monkeypatch.setattr(workflow, "MEMORY_RETRY_PAUSE", 0)
    deps.bedrock.turns = [end_turn("Fine.")]
    out = workflow.run_chat({"user_id": "siva", "message": "hi"}, deps)
    assert len(calls) == 2 and out["reply"] == "Fine." and not out.get("degraded")


def test_memory_still_busy_after_one_retry_ends_in_a_logged_reply(deps, monkeypatch):
    calls = []

    def always_busy(state, d):
        calls.append(1)
        raise MemoryBusy("busy")

    monkeypatch.setitem(workflow.ACTIONS, "fetch_memory", always_busy)
    monkeypatch.setattr(workflow, "MEMORY_RETRY_PAUSE", 0)
    out = workflow.run_chat({"user_id": "siva", "message": "hi"}, deps)
    assert len(calls) == 2                                       # first try + exactly one retry
    assert out["degraded"] is True and "haven't guessed" in out["reply"]
    assert audit_items(deps, "chat_failed")[0]["error"] == "MemoryBusy"


def test_low_time_budget_stops_before_another_claude_turn(deps, monkeypatch):
    monkeypatch.setattr(workflow, "AGENT_TURN_MIN_SECONDS", 10_000)   # pretend almost no time is left
    deps.bedrock.turns = [end_turn("never used")]
    deps.ddb.Table(deps.settings.tasks_table).put_item(
        Item={"user_id": "siva", "task_id": "t1", "title": "x", "status": "open", "due_at": "2026-12-01"})
    out = workflow.run_chat({"user_id": "siva", "message": "hi"}, deps)
    assert out["escalated"] is True and out["turns"] == 0
    assert out["reply"].startswith("I ran out of time after 0 planning steps")
    assert not [c for c in deps.bedrock.calls if c[0] == "converse"]  # no agent turn was started


def test_guard_skips_claude_when_no_time_and_stays_conservative(deps, monkeypatch):
    import guardrails
    deps.bedrock.route = {"memory": ["long_term"], "reason": "t"}
    deps.bedrock.turns = [end_turn("Ravi is in Delhi.")]
    monkeypatch.setattr(guardrails, "seconds_left", lambda state: guardrails.GUARD_MIN_SECONDS - 1)
    out = workflow.run_chat({"user_id": "siva", "message": "Where is Ravi?"}, deps)
    assert out["reply"].startswith("No record yet") and "Delhi" not in out["reply"]
    assert not [c for c in deps.bedrock.calls if c[0] == "check_grounding"]  # no Claude call was made


def test_every_step_gets_the_request_deadline(deps):
    seen = []
    deps.bedrock.set_deadline = lambda seconds: seen.append(seconds)
    deps.bedrock.turns = [end_turn("ok")]
    workflow.run_chat({"user_id": "siva", "message": "hi"}, deps)
    assert seen and all(s is not None and 0 < s <= 22 for s in seen)


def test_a_failing_validate_that_is_not_invalid_input_still_answers(deps, monkeypatch):
    monkeypatch.setitem(workflow.ACTIONS, "validate", lambda s, d: (_ for _ in ()).throw(RuntimeError("boom")))
    out = workflow.run_chat({"user_id": "siva", "message": "hi"}, deps)
    assert out["degraded"] is True


# ---------- sweep ----------
@pytest.fixture
def sweep_deps(deps):
    deps.ses = FakeSes()
    return deps


def test_sweep_failure_midway_logs_what_was_already_claimed_and_sends_nothing(sweep_deps, monkeypatch):
    put_task(sweep_deps, user="a", task_id="t1")
    put_task(sweep_deps, user="b", task_id="t2")
    real = workflow.ACTIONS["claim_task"]
    seen = []

    def second_one_fails(task, d):
        seen.append(task["task_id"])
        if len(seen) == 2:
            raise RuntimeError("database hiccup")
        return real(task, d)

    monkeypatch.setitem(workflow.ACTIONS, "claim_task", second_one_fails)
    out = workflow.run_sweep({}, sweep_deps)

    assert out["failed"] is True and out["logged"] is True and out["claimed"] == 1   # honest about the partial claim
    assert sweep_deps.ses.sent == []                                                 # claimed, but never emailed: errs toward not nagging
    failed = audit_items(sweep_deps, "sweep_failed")
    assert len(failed) == 1 and failed[0]["error"] == "RuntimeError" and failed[0]["claimed"] == 1


def test_sweep_still_ends_cleanly_if_the_failure_log_also_fails(sweep_deps, monkeypatch):
    put_task(sweep_deps)
    monkeypatch.setitem(workflow.ACTIONS, "claim_task", lambda t, d: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setitem(workflow.ACTIONS, "audit_sweep_failure", lambda s, d: (_ for _ in ()).throw(RuntimeError("y")))
    out = workflow.run_sweep({}, sweep_deps)
    assert out == {"failed": True, "logged": False, "error": "RuntimeError"}


def test_sweep_normal_run_is_unchanged(sweep_deps):
    put_task(sweep_deps)
    first, second = workflow.run_sweep({}, sweep_deps), workflow.run_sweep({}, sweep_deps)
    assert first["emails_sent"] == 1 and second["skipped_window"] == 1
    assert get_task(sweep_deps)["followup_count"] == 1


def test_chaos_token_never_ends_up_in_audit_records(sweep_deps):
    import dataclasses

    from test_chaos import TOKEN, FakeSecrets
    sweep_deps.settings = dataclasses.replace(sweep_deps.settings, chaos_secret_arn="arn:x")
    sweep_deps.secrets = FakeSecrets()
    put_task(sweep_deps)
    workflow.run_sweep({"faults": ["claim_task"], "chaos_token": TOKEN}, sweep_deps)
    dump = json.dumps(sweep_deps.ddb.Table(sweep_deps.settings.audit_table).scan()["Items"], default=str)
    assert TOKEN not in dump
