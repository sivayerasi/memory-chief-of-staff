"""End-to-end walking skeleton through the local runner (same flow as the chat state machine)."""
from boto3.dynamodb.conditions import Key
from runner import run_chat


def _audit_items(deps, user_id):
    table = deps.ddb.Table(deps.settings.audit_table)
    return table.query(KeyConditionExpression=Key("user_id").eq(user_id))["Items"]


def test_chat_round_trip_writes_audit_with_memory_type(deps):
    deps.bedrock.route = {"memory": ["long_term", "not_a_type", "long_term"], "reason": "asks about a person"}
    deps.bedrock.answer = "No record yet for Ravi."

    out = run_chat({"user_id": "siva", "message": "Where is Ravi based?"}, deps)

    assert out["reply"] == "No record yet for Ravi."
    assert out["memory_used"] == ["long_term"]  # unknown types dropped, duplicates removed
    assert out["turns"] == 1 and out["escalated"] is False

    items = _audit_items(deps, "siva")
    assert len(items) == 1
    assert items[0]["memory_types"] == ["long_term"]
    assert items[0]["route_reason"] == "asks about a person"
    assert items[0]["request_id"] == out["request_id"]


def test_router_failure_falls_back_to_all_memory(deps):
    deps.bedrock.route_error = ValueError("model did not call route_query")

    out = run_chat({"user_id": "siva", "message": "hello"}, deps)

    assert out["memory_used"] == ["short_term", "long_term", "episodic", "tasks"]
    assert _audit_items(deps, "siva")[0]["route_fallback"] is True
