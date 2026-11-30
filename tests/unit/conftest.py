"""Unit-test fixtures: fake AWS (moto), a scripted fake Claude, and real ChromaDB in a temp folder.

No real AWS calls are possible: credentials are replaced with dummies.
"""
import importlib.util
import os
import sys
from pathlib import Path

# Fake credentials so nothing can reach a real account from unit tests.
for key, value in {
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "AWS_DEFAULT_REGION": "us-east-1",
}.items():
    os.environ[key] = value
os.environ.pop("AWS_PROFILE", None)

import boto3
import pytest
from clients import Deps, set_deps
from common import MemoryFailed
from config import Settings
from moto import mock_aws

ROOT = Path(__file__).resolve().parents[2]
MODEL_CACHE = Path.home() / ".cache" / "siva-cos" / "onnx_models" / "all-MiniLM-L6-v2"


# ---------------- fake Claude ----------------
def end_turn(text):
    return {"stop_reason": "end_turn", "message": {"role": "assistant", "content": [{"text": text}]}}


def tool_use(name, args, tool_id="t1", text=""):
    content = [{"text": text}] if text else []
    content.append({"toolUse": {"toolUseId": tool_id, "name": name, "input": args}})
    return {"stop_reason": "tool_use", "message": {"role": "assistant", "content": content}}


class FakeBedrock:
    """Scripted Claude. `turns` is a list of responses (or callables taking messages)."""

    def __init__(self):
        self.route = {"memory": ["long_term"], "reason": "fact question"}
        self.route_error = None
        self.labels = {}        # fact text -> label dict
        self.action_keys = {}   # action text -> key
        self.grounding = {"grounded": True, "unsupported_claims": []}
        self.turns = []
        self.answer = "Fake answer."
        self.calls = []
        self.last_messages = None

    def forced_tool(self, system, user_text, name, description, schema, max_tokens=400):
        self.calls.append((name, user_text))
        if name == "route_query":
            if self.route_error:
                raise self.route_error
            return self.route
        if name == "label_fact":
            return self.labels.get(user_text, {})
        if name == "action_key":
            return {"action_key": self.action_keys.get(user_text, "")}
        if name == "check_grounding":
            return self.grounding
        raise AssertionError(f"unexpected forced tool {name}")

    def converse_tools(self, system, messages, tool_specs, max_tokens=800):
        self.calls.append(("converse", len(messages)))
        self.last_messages = messages
        if self.turns:
            step = self.turns.pop(0)
            return step(messages) if callable(step) else step
        return end_turn(self.answer)

    def first_prompt(self) -> str:
        return self.last_messages[0]["content"][0]["text"]


# ---------------- memory ----------------
class FakeMemory:
    """Minimal memory: always empty. Used where ChromaDB behaviour doesn't matter."""

    def __init__(self):
        self.calls = []

    def call(self, payload):
        self.calls.append(payload)
        return {"matches": [], "labels": [], "superseded": [], "saved_at": "2026-01-01T00:00:00.000+00:00"}


class InProcessMemory:
    """Runs the real memory Lambda handler (real ChromaDB) in-process against a temp folder."""

    def __init__(self, module):
        self.module = module
        self.calls = []

    def call(self, payload):
        self.calls.append(payload)
        body = self.module.handler(payload, None)
        if not body.get("ok"):
            raise MemoryFailed(body.get("error"))
        return body["result"]


def _load_memory_handler(chroma_dir: Path):
    pytest.importorskip("chromadb")
    os.environ["CHROMA_PATH"] = str(chroma_dir)
    os.environ["ANONYMIZED_TELEMETRY"] = "False"
    sys.path.insert(0, str(ROOT / "src" / "memory"))
    try:
        import embedding  # memory Lambda module

        embedding.MODEL_DIR = MODEL_CACHE  # local cache instead of /opt/models
        spec = importlib.util.spec_from_file_location("memory_handler", ROOT / "src" / "memory" / "handler.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ROOT / "src" / "memory"))
    module._reset()
    return module


@pytest.fixture
def memory_module(tmp_path):
    return _load_memory_handler(tmp_path / "chroma")


# ---------------- DynamoDB + deps ----------------
def _create_tables(ddb, s: Settings):
    def table(name, pk, sk, gsi=None):
        kwargs = {
            "TableName": name,
            "KeySchema": [{"AttributeName": pk, "KeyType": "HASH"}, {"AttributeName": sk, "KeyType": "RANGE"}],
            "AttributeDefinitions": [
                {"AttributeName": pk, "AttributeType": "S"},
                {"AttributeName": sk, "AttributeType": "S"},
            ],
            "BillingMode": "PAY_PER_REQUEST",
        }
        if gsi:
            kwargs["AttributeDefinitions"] += [{"AttributeName": a, "AttributeType": "S"} for a in gsi[1:]]
            kwargs["GlobalSecondaryIndexes"] = [{
                "IndexName": gsi[0],
                "KeySchema": [{"AttributeName": gsi[1], "KeyType": "HASH"},
                              {"AttributeName": gsi[2], "KeyType": "RANGE"}],
                "Projection": {"ProjectionType": "ALL"},
            }]
        ddb.create_table(**kwargs)

    table(s.tasks_table, "user_id", "task_id", gsi=("by_status_due", "status", "due_at"))
    table(s.episodes_table, "user_id", "sk")
    table(s.audit_table, "user_id", "sk")
    table(s.sessions_table, "user_id", "sk")


@pytest.fixture
def settings():
    return Settings(
        region="us-east-1",
        model_id="us.anthropic.claude-sonnet-4-6",
        tasks_table="t-tasks",
        episodes_table="t-episodes",
        audit_table="t-audit",
        sessions_table="t-sessions",
        memory_function="t-memory",
        sender_email="test@example.com",
    )


@pytest.fixture
def deps(settings):
    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        _create_tables(ddb, settings)
        d = Deps(settings=settings, bedrock=FakeBedrock(), memory=FakeMemory(), ddb=ddb, ses=None)
        set_deps(d)
        yield d
        set_deps(None)


@pytest.fixture
def real_deps(deps, memory_module):
    """deps with the real memory Lambda (ChromaDB) running in-process."""
    deps.memory = InProcessMemory(memory_module)
    return deps
