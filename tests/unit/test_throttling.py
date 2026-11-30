"""Claude throttling (account limit: 10 requests/minute): retry within the deadline, degrade otherwise."""
import pytest
from botocore.exceptions import ClientError
from clients.bedrock import Bedrock
from conftest import end_turn, tool_use
from errors import BedrockThrottled
from workflow import run_chat

OK = {"output": {"message": {"role": "assistant", "content": [{"text": "hi"}]}}, "stopReason": "end_turn"}


def throttle():
    return ClientError({"Error": {"Code": "ThrottlingException", "Message": "Too many requests"}}, "Converse")


class FakeClient:
    def __init__(self, failures):
        self.failures = failures
        self.calls = 0

    def converse(self, **_):
        self.calls += 1
        if self.calls <= self.failures:
            raise throttle()
        return OK


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_throttled_call_is_retried_and_succeeds():
    clock = Clock()
    client = FakeClient(failures=2)
    bedrock = Bedrock(client, "m", sleep=clock.sleep, clock=clock)
    bedrock.set_deadline(25)
    assert bedrock.text("s", []) == "hi"
    assert client.calls == 3
    assert clock.now < 10  # waited, but well inside the budget


def test_gives_up_before_the_deadline():
    clock = Clock()
    client = FakeClient(failures=100)
    bedrock = Bedrock(client, "m", sleep=clock.sleep, clock=clock)
    bedrock.set_deadline(12)
    with pytest.raises(BedrockThrottled):
        bedrock.text("s", [])
    assert clock.now <= 12 - 4  # stopped with time left to send a reply


def test_other_errors_are_not_retried():
    class Broken:
        calls = 0

        def converse(self, **_):
            self.calls += 1
            raise ClientError({"Error": {"Code": "ValidationException", "Message": "bad"}}, "Converse")

    client = Broken()
    with pytest.raises(ClientError):
        Bedrock(client, "m", sleep=lambda s: None).text("s", [])
    assert client.calls == 1


def test_route_throttled_falls_back_to_all_memory(deps):
    deps.bedrock.route_error = BedrockThrottled("busy")
    out = run_chat({"user_id": "siva", "message": "hello"}, deps)
    assert out["memory_used"] == ["short_term", "long_term", "episodic", "tasks"]
    assert out["route_reason"].startswith("Claude busy")


def test_guard_throttled_is_conservative(deps):
    def busy(*_args, **_kwargs):
        raise BedrockThrottled("busy")

    deps.bedrock.route = {"memory": ["long_term"], "reason": "t"}
    deps.bedrock.turns = [end_turn("Ravi is in Delhi.")]
    original = deps.bedrock.forced_tool
    deps.bedrock.forced_tool = lambda system, text, name, *a, **k: (
        busy() if name == "check_grounding" else original(system, text, name, *a, **k))
    out = run_chat({"user_id": "siva", "message": "Where is Ravi?"}, deps)
    assert out["reply"].startswith("No record yet") and "Delhi" not in out["reply"]


def test_inline_labels_skip_the_labelling_call(real_deps):
    d = real_deps
    d.bedrock.route = {"memory": ["long_term"], "reason": "t"}
    d.bedrock.turns = [
        tool_use("save_fact", {"text": "Ravi moved to Mumbai", "subject": "ravi", "attribute": "location",
                               "value": "Mumbai"}),
        end_turn("Saved."),
    ]
    run_chat({"user_id": "siva", "message": "Ravi moved to Mumbai"}, d)
    assert not [c for c in d.bedrock.calls if c[0] == "label_fact"]


def test_existing_labels_are_shown_for_reuse(real_deps):
    d = real_deps
    d.bedrock.route = {"memory": ["long_term"], "reason": "t"}
    d.bedrock.turns = [tool_use("save_fact", {"text": "Ravi's office is in Pune", "subject": "ravi",
                                              "attribute": "location", "value": "Pune"}), end_turn("ok")]
    run_chat({"user_id": "siva", "message": "Ravi's office is in Pune"}, d)
    run_chat({"user_id": "siva", "message": "Ravi moved"}, d)
    assert "Existing fact labels (reuse in save_fact): ravi/location" in d.bedrock.first_prompt()


def test_inline_action_key_skips_normalising_call(deps):
    deps.bedrock.route = {"memory": ["episodic"], "reason": "t"}
    deps.bedrock.turns = [tool_use("store_episode", {"action": "Emailed Ravi", "outcome": "No reply",
                                                     "success": False, "action_key": "email:ravi"}),
                          end_turn("Noted.")]
    run_chat({"user_id": "siva", "message": "Emailed Ravi, no reply"}, deps)
    assert not [c for c in deps.bedrock.calls if c[0] == "action_key"]
    item = deps.ddb.Table(deps.settings.episodes_table).scan()["Items"][0]
    assert item["action_key"] == "email:ravi"
