"""Chaos plumbing (ADR-014): token-gated faults, failure logging, invariants under injected faults."""
import dataclasses
import json

import faults
import pytest
import workflow
from actions import audit_failure, sweep, validate
from conftest import end_turn
from test_sweep import FakeSes, get_task, put_task
from workflow import run_chat, run_sweep

TOKEN = "s3cret-chaos-token"


class FakeSecrets:
    def __init__(self):
        self.calls = 0
        self.value = TOKEN

    def get_secret_value(self, SecretId):
        self.calls += 1
        return {"SecretString": self.value}


@pytest.fixture
def chaos(deps):
    faults._token_cache.clear()
    deps.settings = dataclasses.replace(deps.settings, chaos_secret_arn="arn:aws:secretsmanager:x:1:secret:t")
    deps.secrets = FakeSecrets()
    return deps


def test_faults_need_the_token(chaos):
    state = validate.run({"user_id": "siva", "message": "hi", "faults": ["route"]}, chaos)
    assert state["faults"] == []


def test_wrong_token_rejected(chaos):
    state = validate.run({"user_id": "siva", "message": "hi", "faults": ["route"], "chaos_token": "nope"}, chaos)
    assert state["faults"] == []


def test_right_token_accepted_and_removed(chaos):
    payload = {"user_id": "siva", "message": "hi", "faults": ["route", "bogus"], "chaos_token": TOKEN}
    state = validate.run(payload, chaos)
    assert state["faults"] == ["route"]
    assert "chaos_token" not in state and "chaos_token" not in json.dumps(state)


def test_token_is_cached(chaos):
    for _ in range(3):
        validate.run({"user_id": "siva", "message": "hi", "faults": ["route"], "chaos_token": TOKEN}, chaos)
    assert chaos.secrets.calls == 1


def test_rotated_token_takes_effect_after_ttl(chaos, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(faults.time, "monotonic", lambda: clock[0])
    ask = {"user_id": "siva", "message": "hi", "faults": ["route"]}
    assert validate.run({**ask, "chaos_token": TOKEN}, chaos)["faults"] == ["route"]

    chaos.secrets.value = "rotated-token"            # token rotated in Secrets Manager
    assert validate.run({**ask, "chaos_token": TOKEN}, chaos)["faults"] == ["route"]  # cached, within TTL
    clock[0] += faults.TOKEN_TTL_SECONDS + 1
    assert validate.run({**ask, "chaos_token": TOKEN}, chaos)["faults"] == []         # old token now dead
    assert validate.run({**ask, "chaos_token": "rotated-token"}, chaos)["faults"] == ["route"]


def test_route_fault_degrades_to_all_memory(chaos):
    out = run_chat({"user_id": "siva", "message": "hi", "faults": ["route"], "chaos_token": TOKEN}, chaos)
    assert out["memory_used"] == ["short_term", "long_term", "episodic", "tasks"]


def test_audit_failure_logs_and_replies_honestly(deps):
    state = validate.run({"user_id": "siva", "message": "Where is Ravi?"}, deps)
    state["route"] = {"memory": ["long_term"]}
    state["error"] = {"Error": "InjectedFault", "Cause": json.dumps({"errorMessage": "injected fault at audit"})}
    out = audit_failure.run(state, deps)

    assert out["degraded"] is True and "haven't guessed" in out["reply"]
    item = deps.ddb.Table(deps.settings.audit_table).scan()["Items"][0]
    assert item["kind"] == "chat_failed" and item["request_id"] == state["request_id"]
    assert item["error"] == "InjectedFault" and item["cause"] == "injected fault at audit"


@pytest.mark.parametrize("step", ["fetch_memory", "agent_turn", "guard", "audit"])
def test_chat_step_faults_become_logged_honest_replies(deps, step):
    deps.settings = dataclasses.replace(deps.settings, test_mode=True)
    deps.bedrock.turns = [end_turn("Mumbai")]

    out = run_chat({"user_id": "siva", "message": "Where is Ravi?", "faults": [step]}, deps)

    assert out["degraded"] is True and "haven't guessed" in out["reply"]
    items = deps.ddb.Table(deps.settings.audit_table).scan()["Items"]
    failed = [i for i in items if i["kind"] == "chat_failed"]
    assert len(failed) == 1 and failed[0]["error"] == "InjectedFault" and failed[0]["faults"] == [step]


def test_failure_path_reply_even_if_logging_also_fails(deps, monkeypatch):
    deps.settings = dataclasses.replace(deps.settings, test_mode=True)
    monkeypatch.setitem(workflow.ACTIONS, "audit_failure", lambda state, d: (_ for _ in ()).throw(RuntimeError("db down")))
    out = run_chat({"user_id": "siva", "message": "hi", "faults": ["agent_turn"]}, deps)
    assert out["degraded"] is True and out["reply"] == workflow.DEGRADED_REPLY


# ---------- sweep invariants under faults ----------
@pytest.fixture
def sweep_chaos(chaos):
    chaos.ses = FakeSes()
    put_task(chaos)
    return chaos


def _run(deps, fault):
    return run_sweep({"faults": [fault], "chaos_token": TOKEN}, deps)


def test_claim_fault_sends_nothing(sweep_chaos):
    out = _run(sweep_chaos, "claim_task")
    assert out["failed"] is True and out["logged"] is True
    assert sweep_chaos.ses.sent == [] and get_task(sweep_chaos)["followup_count"] == 0


def test_send_fault_after_claim_never_double_sends(sweep_chaos):
    first = _run(sweep_chaos, "send_digest")
    second = run_sweep({}, sweep_chaos)  # no fault, still inside the window
    assert first["emails_failed"] == 1 and second["skipped_window"] == 1
    assert sweep_chaos.ses.sent == []  # errs toward not nagging


def test_list_fault_sends_nothing(sweep_chaos):
    out = _run(sweep_chaos, "list_due_tasks")
    assert out["failed"] is True and out["logged"] is True
    assert sweep_chaos.ses.sent == []


def test_sweep_failure_is_logged(sweep_chaos):
    out = sweep.audit_sweep_failure({"error": {"Error": "InjectedFault"}, "faults": ["claim_task"]}, sweep_chaos)
    assert out["failed"] is True
    items = [i for i in sweep_chaos.ddb.Table(sweep_chaos.settings.audit_table).scan()["Items"]
             if i["kind"] == "sweep_failed"]
    assert items and items[0]["faults"] == ["claim_task"]


def test_metrics_are_emf_lines(deps, capsys):
    import metrics

    metrics.emit("MemoryMiss")
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["MemoryMiss"] == 1
    assert line["_aws"]["CloudWatchMetrics"][0]["Namespace"] == "SivaCos/ChiefOfStaff"
