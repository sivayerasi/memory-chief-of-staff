import json

import pytest
from errors import InvalidInput
from handler import handler


def test_unknown_action_raises(deps):
    with pytest.raises(InvalidInput):
        handler({"action": "nope", "state": {}}, None)


def test_dispatches_validate(deps):
    out = handler({"action": "validate", "state": {"user_id": "siva", "message": "hi"}}, None)
    assert out["user_id"] == "siva"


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
