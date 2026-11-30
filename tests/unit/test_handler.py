import json

import pytest
from common import InvalidInput
from conftest import end_turn
from handler import handler


def test_unknown_event_is_rejected(deps):
    with pytest.raises(InvalidInput):
        handler({"action": "validate", "state": {}}, None)
    with pytest.raises(InvalidInput):
        handler("not a dict", None)


def test_sweep_event_runs_the_sweep(deps):
    out = handler({"workflow": "sweep", "user_ids": ["nobody"]}, None)
    assert out["due"] == 0 and out["claimed"] == 0


def test_sweep_event_ignores_unexpected_keys(deps):
    out = handler({"workflow": "sweep", "tasks": [{"user_id": "x", "task_id": "y"}], "claims": ["bad"]}, None)
    assert out["due"] == 0  # only user_ids / faults / chaos_token are read from the event


def _chat(body, **extra):
    return {"rawPath": "/api/chat", "requestContext": {"http": {"method": "POST"}},
            "body": body if isinstance(body, str) or body is None else json.dumps(body), **extra}


def test_chat_endpoint_returns_the_reply_json(deps):
    deps.bedrock.route = {"memory": ["long_term"], "reason": "fact"}
    deps.bedrock.turns = [end_turn("No record yet.")]
    resp = handler(_chat({"user_id": "siva", "message": "Where is Ravi?"}), None)
    body = json.loads(resp["body"])
    assert resp["statusCode"] == 200 and resp["headers"]["content-type"] == "application/json"
    assert body["reply"] == "No record yet." and body["memory_used"] == ["long_term"] and body["turns"] == 1


def test_chat_endpoint_accepts_a_base64_body(deps):
    import base64
    raw = base64.b64encode(json.dumps({"user_id": "siva", "message": "hi"}).encode()).decode()
    resp = handler(_chat(raw, isBase64Encoded=True), None)
    assert resp["statusCode"] == 200


@pytest.mark.parametrize("body", [None, "", "not json", "[]", '{"user_id": "bad id", "message": "hi"}',
                                  '{"user_id": "siva", "message": "  "}', "{}"])
def test_chat_endpoint_rejects_bad_input_with_400(deps, body):
    resp = handler(_chat(body), None)
    out = json.loads(resp["body"])
    assert resp["statusCode"] == 400 and out["invalid"] is True and out["reply"].startswith("Invalid input")


def test_chat_endpoint_never_returns_a_stack_trace(deps):
    resp = handler(_chat({"user_id": "bad id", "message": "hi"}), None)
    assert "Traceback" not in resp["body"] and "File \"" not in resp["body"]


def _http(user_id):
    return {
        "rawPath": "/api/tasks",
        "requestContext": {"http": {"method": "GET"}},
        "queryStringParameters": {"user_id": user_id} if user_id is not None else None,
    }


def test_tasks_endpoint_returns_only_this_users_open_tasks(deps):
    table = deps.ddb.Table(deps.settings.tasks_table)
    table.put_item(Item={"user_id": "siva", "task_id": "t1", "title": "Book hotel", "status": "open", "due_at": "2026-12-01"})
    table.put_item(Item={"user_id": "siva", "task_id": "t2", "title": "Old task", "status": "done", "due_at": "2026-11-01"})
    table.put_item(Item={"user_id": "other", "task_id": "t3", "title": "Not yours", "status": "open", "due_at": "2026-12-02"})

    resp = handler(_http("siva"), None)
    body = json.loads(resp["body"])
    assert resp["statusCode"] == 200
    assert [t["task_id"] for t in body["tasks"]] == ["t1"]


def test_tasks_endpoint_rejects_bad_user_id(deps):
    resp = handler(_http("bad id"), None)
    assert resp["statusCode"] == 400
