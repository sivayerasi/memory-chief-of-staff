"""Full chat flow through the local runner (same order and loop rules as the state machine)."""
import dataclasses

from boto3.dynamodb.conditions import Key
from conftest import end_turn, tool_use
from runner import run_chat


def audit_items(deps, user_id="siva"):
    return deps.ddb.Table(deps.settings.audit_table).query(
        KeyConditionExpression=Key("user_id").eq(user_id))["Items"]


def chat(deps, message, route, *turns, user="siva"):
    deps.bedrock.route = {"memory": route, "reason": "test"}
    deps.bedrock.turns = list(turns)
    return run_chat({"user_id": user, "message": message}, deps)


# ---------- Gate 2: fresher fact wins, across sessions ----------
def test_fresher_fact_reconciled_across_sessions(real_deps):
    d = real_deps
    d.bedrock.labels = {
        "Ravi's office is in Pune": {"subject": "ravi", "attribute": "location", "value": "Pune"},
        "Ravi moved to Mumbai": {"subject": "ravi", "attribute": "location", "value": "Mumbai"},
    }
    chat(d, "Ravi's office is in Pune.", ["long_term"],
         tool_use("save_fact", {"text": "Ravi's office is in Pune"}), end_turn("Saved."))
    out2 = chat(d, "Update: Ravi moved to Mumbai.", ["long_term"],
                tool_use("save_fact", {"text": "Ravi moved to Mumbai"}), end_turn("Updated."))
    assert out2["tools_called"] == ["save_fact"]

    out3 = chat(d, "Where is Ravi based?", ["long_term"], end_turn("Mumbai (updated from Pune)."))

    prompt = d.bedrock.first_prompt()
    assert "CURRENT: Ravi moved to Mumbai" in prompt
    assert "CHANGED FROM: Ravi's office is in Pune" in prompt
    assert "CURRENT: Ravi's office is in Pune" not in prompt  # stale value never presented as current
    assert out3["memory_status"] == {"long_term": "hit"}


def test_label_drift_still_prefers_newer_fact(real_deps):
    d = real_deps
    d.bedrock.labels = {
        "Ravi's office is in Pune": {"subject": "ravi", "attribute": "office_city", "value": "Pune"},
        "Ravi is now based in Mumbai": {"subject": "ravi", "attribute": "location", "value": "Mumbai"},
    }
    chat(d, "x", ["long_term"], tool_use("save_fact", {"text": "Ravi's office is in Pune"}), end_turn("ok"))
    chat(d, "y", ["long_term"], tool_use("save_fact", {"text": "Ravi is now based in Mumbai"}), end_turn("ok"))
    chat(d, "Where is Ravi based?", ["long_term"], end_turn("Mumbai."))

    prompt = d.bedrock.first_prompt()
    assert prompt.index("CURRENT: Ravi is now based in Mumbai") < prompt.index("CURRENT: Ravi's office is in Pune")
    assert "Possibly replaces older: Ravi's office is in Pune" in prompt


# ---------- Day-4 reliability ----------
def test_memory_miss_says_no_record_yet_and_guard_blocks_invention(deps):
    deps.bedrock.grounding = {"grounded": False, "unsupported_claims": ["Ravi is in Delhi"]}
    out = chat(deps, "Where is Ravi based?", ["long_term"], end_turn("Ravi is in Delhi."))

    assert "no record yet" in deps.bedrock.first_prompt().lower()
    assert out["memory_status"] == {"long_term": "miss"}
    assert out["reply"].startswith("No record yet")
    assert "Delhi" not in out["reply"]
    guard = audit_items(deps)[0]["guard"]
    assert guard["replaced"] is True and guard["unsupported"] == ["Ravi is in Delhi"]


def test_honest_answer_on_miss_is_kept(deps):
    out = chat(deps, "Where is Ravi based?", ["long_term"], end_turn("No record yet for Ravi's location."))
    assert out["reply"] == "No record yet for Ravi's location."


def test_memory_unavailable_degrades_without_crash(deps):
    deps.settings = dataclasses.replace(deps.settings, test_mode=True)
    deps.bedrock.route = {"memory": ["long_term"], "reason": "t"}
    deps.bedrock.turns = [end_turn("I couldn't check that right now.")]
    out = run_chat({"user_id": "siva", "message": "Where is Ravi?", "faults": ["memory_lambda"]}, deps)

    assert out["memory_status"] == {"long_term": "unavailable"}
    assert "UNAVAILABLE" in deps.bedrock.first_prompt()
    assert audit_items(deps)[0]["memory_status"] == {"long_term": "unavailable"}


def test_turn_cap_escalates_and_blocks_task(deps):
    looping = [tool_use("create_task", {"title": "Book Delhi hotel"}, tool_id="c")] + [
        tool_use("list_open_tasks", {"user_id": "siva"}, tool_id=f"t{i}") for i in range(10)
    ]
    out = chat(deps, "Plan the Delhi trip", ["tasks"], *looping)

    assert out["turns"] == 5 and out["escalated"] is True
    assert "stuck after 5 planning steps" in out["reply"]
    tasks = deps.ddb.Table(deps.settings.tasks_table).scan()["Items"]
    assert [t["status"] for t in tasks] == ["blocked"]
    item = audit_items(deps)[0]
    assert item["escalated"] is True and item["blocked_tasks"] == [tasks[0]["task_id"]]


def test_tool_failure_is_reported_not_raised(deps):
    deps.settings = dataclasses.replace(deps.settings, test_mode=True)
    deps.bedrock.route = {"memory": ["tasks"], "reason": "t"}
    deps.bedrock.turns = [tool_use("list_open_tasks", {"user_id": "siva"}), end_turn("Couldn't check tasks.")]
    out = run_chat({"user_id": "siva", "message": "pending?", "faults": ["tool:list_open_tasks"]}, deps)
    assert out["reply"] == "Couldn't check tasks."
    assert audit_items(deps)[0]["tools_called"] == [{"tool": "list_open_tasks", "memory": "tasks", "ok": False}]


# ---------- memory types ----------
def test_audit_records_memory_type_per_tool(deps):
    chat(deps, "Remind me to book the hotel by 2026-12-05", ["tasks"],
         tool_use("create_task", {"title": "Book hotel", "due_at": "2026-12-05"}), end_turn("Task created."))
    item = audit_items(deps)[0]
    assert item["memory_types"] == ["tasks"]
    assert item["tools_called"] == [{"tool": "create_task", "memory": "tasks", "ok": True}]


def test_short_term_history_persists_across_sessions(deps):
    chat(deps, "We're planning a Delhi trip in December.", ["short_term"], end_turn("Great, noted."))
    chat(deps, "Continue where we left off.", ["short_term"], end_turn("Continuing the Delhi plan."))

    prompt = deps.bedrock.first_prompt()
    assert "user: We're planning a Delhi trip in December." in prompt
    assert "assistant: Great, noted." in prompt


def test_episode_stored_then_recalled_by_same_key(deps):
    deps.bedrock.action_keys = {
        "Emailed Ravi on Friday about the budget": "email:ravi",
        "Did emailing Ravi on Friday work last time?": "email:ravi",
    }
    chat(deps, "I emailed Ravi on Friday about the budget, no reply.", ["episodic"],
         tool_use("store_episode", {"action": "Emailed Ravi on Friday about the budget",
                                    "outcome": "No reply", "success": False}),
         end_turn("Noted."))
    out = chat(deps, "Did emailing Ravi on Friday work last time?", ["episodic"], end_turn("It didn't."))

    assert out["memory_status"] == {"episodic": "hit"}
    assert "Emailed Ravi on Friday about the budget -> No reply (did not work)" in deps.bedrock.first_prompt()


def test_complete_task_closes_it(deps):
    chat(deps, "Track: book hotel", ["tasks"], tool_use("create_task", {"title": "Book hotel"}), end_turn("ok"))
    task_id = deps.ddb.Table(deps.settings.tasks_table).scan()["Items"][0]["task_id"]
    chat(deps, "Hotel booked", ["tasks"], tool_use("complete_task", {"task_id": task_id}), end_turn("Done."))
    assert deps.ddb.Table(deps.settings.tasks_table).scan()["Items"][0]["status"] == "done"


def test_user_id_comes_from_request_not_model(deps):
    deps.ddb.Table(deps.settings.tasks_table).put_item(
        Item={"user_id": "other", "task_id": "x", "title": "Other's task", "status": "open", "due_at": "2026-12-01"})
    chat(deps, "pending?", ["tasks"], tool_use("list_open_tasks", {"user_id": "other"}), end_turn("None."))
    tool_result = deps.bedrock.last_messages[2]["content"][0]["toolResult"]["content"][0]["text"]
    assert "Other's task" not in tool_result


def test_lowered_turn_cap_escalates_after_one_turn(deps):
    deps.bedrock.route = {"memory": ["tasks"], "reason": "t"}
    deps.bedrock.turns = [tool_use("create_task", {"title": "Book hotel"}), end_turn("never reached")]
    out = run_chat({"user_id": "siva", "message": "Track: book hotel", "max_turns": 1}, deps)
    assert out["turns"] == 1 and out["escalated"] is True
    assert "stuck after 1 planning step and" in out["reply"] and "marked 1 task as blocked" in out["reply"]
    assert deps.ddb.Table(deps.settings.tasks_table).scan()["Items"][0]["status"] == "blocked"


# ---------- routed memory is enforced on read tools (ADR-002) ----------
def _tool_result_text(deps, index=2):
    return deps.bedrock.last_messages[index]["content"][0]["toolResult"]["content"][0]["text"]


def test_read_tool_outside_the_route_is_blocked_and_audited(deps):
    deps.ddb.Table(deps.settings.tasks_table).put_item(
        Item={"user_id": "siva", "task_id": "t1", "title": "Secret task", "status": "open", "due_at": "2026-12-01"})
    out = chat(deps, "show the long term memory storage", ["long_term"],
               tool_use("list_open_tasks", {"user_id": "siva"}, tool_id="a"),
               tool_use("recall_episodes", {"action": "anything"}, tool_id="b"),
               end_turn("Only long-term facts: none yet."))

    result = _tool_result_text(deps)
    assert "was not run" in result and "tasks memory was not consulted" in result
    assert "Secret task" not in result                      # nothing was fetched
    item = audit_items(deps)[0]
    assert item["memory_types"] == ["long_term"]
    assert [(t["tool"], t["ok"], t.get("blocked")) for t in item["tools_called"]] == [
        ("list_open_tasks", False, True), ("recall_episodes", False, True)]
    assert out["tools_called"] == ["list_open_tasks", "recall_episodes"]


def test_read_tool_inside_the_route_still_works(deps):
    deps.ddb.Table(deps.settings.tasks_table).put_item(
        Item={"user_id": "siva", "task_id": "t1", "title": "Book hotel", "status": "open", "due_at": "2026-12-01"})
    chat(deps, "what's pending?", ["tasks"], tool_use("list_open_tasks", {"user_id": "siva"}), end_turn("Hotel."))
    assert "Book hotel" in _tool_result_text(deps)
    assert audit_items(deps)[0]["tools_called"] == [{"tool": "list_open_tasks", "memory": "tasks", "ok": True}]


def test_write_tools_are_not_restricted_by_the_route(deps):
    chat(deps, "Ravi moved to Mumbai", ["long_term"],
         tool_use("create_task", {"title": "Tell the team"}), end_turn("Noted and tracked."))
    assert deps.ddb.Table(deps.settings.tasks_table).scan()["Count"] == 1


def test_broad_route_allows_every_read_tool(deps):
    chat(deps, "what do you know about me?", ["long_term", "episodic", "tasks", "short_term"],
         tool_use("list_open_tasks", {"user_id": "siva"}, tool_id="a"),
         tool_use("recall_episodes", {"action": "x"}, tool_id="b"),
         end_turn("Nothing yet."))
    assert all(t.get("blocked") is None for t in audit_items(deps)[0]["tools_called"])


def test_blocked_call_does_not_count_as_a_successful_lookup(deps):
    deps.bedrock.grounding = {"grounded": False, "unsupported_claims": ["You have a Delhi trip"]}
    out = chat(deps, "show my long-term memory", ["long_term"],
               tool_use("list_open_tasks", {"user_id": "siva"}), end_turn("You have a Delhi trip."))
    assert out["reply"].startswith("No record yet") and "Delhi" not in out["reply"]
