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


# ---------- "New conversation": POST /api/session/reset ----------
def _reset(user_id, **extra):
    body = {"user_id": user_id} if user_id is not None else {}
    return {
        "rawPath": "/api/session/reset",
        "requestContext": {"http": {"method": "POST"}},
        "body": json.dumps(body),
        **extra,
    }


def test_reset_clears_only_this_users_messages(deps):
    from tools import sessions

    for user in ("siva", "other"):
        sessions.append(user, "user", "hello", deps)
        sessions.append(user, "assistant", "hi", deps)
    deps.ddb.Table(deps.settings.tasks_table).put_item(
        Item={"user_id": "siva", "task_id": "t1", "title": "Keep me", "status": "open", "due_at": "2026-12-01"})
    deps.ddb.Table(deps.settings.episodes_table).put_item(
        Item={"user_id": "siva", "sk": "email:ravi#2026", "action_key": "email:ravi", "outcome": "no reply"})

    resp = handler(_reset("siva"), None)
    body = json.loads(resp["body"])

    assert resp["statusCode"] == 200 and body["messages_deleted"] == 2
    assert sessions.load_recent("siva", deps) == []
    assert len(sessions.load_recent("other", deps)) == 2          # other users untouched
    assert json.loads(handler(_http("siva"), None)["body"])["tasks"][0]["title"] == "Keep me"
    assert deps.ddb.Table(deps.settings.episodes_table).scan()["Count"] == 1
    audit = [i for i in deps.ddb.Table(deps.settings.audit_table).scan()["Items"] if i["kind"] == "session_reset"]
    assert audit and audit[0]["user_id"] == "siva" and audit[0]["messages_deleted"] == 2


def test_reset_with_no_history_is_fine(deps):
    resp = handler(_reset("brand-new"), None)
    assert resp["statusCode"] == 200 and json.loads(resp["body"])["messages_deleted"] == 0


def test_reset_clears_more_than_one_page_of_messages(deps):
    from tools import sessions

    for i in range(30):
        deps.ddb.Table(deps.settings.sessions_table).put_item(
            Item={"user_id": "siva", "sk": f"2026-01-01T00:00:{i:02d}#user", "role": "user", "text": "x", "at": "t"})
    assert json.loads(handler(_reset("siva"), None)["body"])["messages_deleted"] == 30
    assert sessions.load_recent("siva", deps, limit=50) == []


@pytest.mark.parametrize("body", [None, "", "not json", "[]", '{"user_id": "bad id"}', '{"user_id": ""}', "{}"])
def test_reset_rejects_bad_input(deps, body):
    event = {"rawPath": "/api/session/reset", "requestContext": {"http": {"method": "POST"}}, "body": body}
    assert handler(event, None)["statusCode"] == 400


def test_reset_only_accepts_post(deps):
    event = {"rawPath": "/api/session/reset", "requestContext": {"http": {"method": "GET"}}}
    assert handler(event, None)["statusCode"] == 404
