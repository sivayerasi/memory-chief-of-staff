"""Unit-test fixtures: fake AWS (moto) and a fake Claude. No real AWS calls."""
import os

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
from config import Settings
from moto import mock_aws


class FakeBedrock:
    def __init__(self, route=None, answer="Fake answer.", route_error=None):
        self.route = route if route is not None else {"memory": ["long_term"], "reason": "fact question"}
        self.answer = answer
        self.route_error = route_error
        self.calls = []

    def forced_tool(self, system, user_text, name, description, schema, max_tokens=400):
        self.calls.append(("forced_tool", name, user_text))
        if self.route_error:
            raise self.route_error
        return self.route

    def text(self, system, messages, max_tokens=800):
        self.calls.append(("text", messages))
        return self.answer


class FakeMemory:
    def __init__(self):
        self.calls = []

    def call(self, payload):
        self.calls.append(payload)
        return {"matches": []}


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
