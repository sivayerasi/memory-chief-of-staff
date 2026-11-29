"""Memory Lambda against real ChromaDB (temp folder): supersede, successor recall, isolation."""


def call(module, **event):
    body = module.handler(event, None)
    assert body["ok"], body
    return body["result"]


LOC = {"subject": "Ravi", "attribute": "Location"}


def test_new_fact_supersedes_old_one_with_same_label(memory_module):
    first = call(memory_module, op="save", user_id="u1", text="Ravi's office is in Pune", label={**LOC, "value": "Pune"})
    second = call(memory_module, op="save", user_id="u1", text="Ravi moved to Mumbai", label={**LOC, "value": "Mumbai"})

    assert [s["id"] for s in second["superseded"]] == [first["id"]]
    got = memory_module._get_collection().get(ids=[first["id"], second["id"]], include=["metadatas"])
    meta = dict(zip(got["ids"], got["metadatas"]))
    assert meta[first["id"]]["status"] == "superseded"
    assert meta[first["id"]]["superseded_by"] == second["id"]
    assert meta[second["id"]]["status"] == "active"
    assert meta[second["id"]]["previous_value"] == "Pune"
    assert meta[second["id"]]["subject"] == "ravi" and meta[second["id"]]["attribute"] == "location"


def test_recall_always_brings_the_replacement(memory_module):
    call(memory_module, op="save", user_id="u1", text="Ravi's office is in Pune", label={**LOC, "value": "Pune"})
    call(memory_module, op="save", user_id="u1", text="Ravi moved to Mumbai", label={**LOC, "value": "Mumbai"})

    # k=1 and a query that matches the OLD wording best: the new fact must still come back.
    matches = call(memory_module, op="recall", user_id="u1", query="Pune office", k=1)["matches"]
    texts = [x["text"] for x in matches]
    assert "Ravi moved to Mumbai" in texts
    assert matches[0]["text"] == "Ravi moved to Mumbai"  # newest first


def test_recall_is_bounded_and_isolated_per_user(memory_module):
    for i in range(8):
        call(memory_module, op="save", user_id="u1", text=f"Fact number {i} about Ravi")
    call(memory_module, op="save", user_id="u2", text="Ravi secret for another user")
    matches = call(memory_module, op="recall", user_id="u1", query="Ravi", k=50)["matches"]
    assert len(matches) == 5
    assert all(x["metadata"]["user_id"] == "u1" for x in matches)


def test_labels_lists_active_labels_only(memory_module):
    call(memory_module, op="save", user_id="u1", text="Ravi's office is in Pune", label={**LOC, "value": "Pune"})
    call(memory_module, op="save", user_id="u1", text="Ravi moved to Mumbai", label={**LOC, "value": "Mumbai"})
    call(memory_module, op="save", user_id="u1", text="Ravi's manager is Meena",
         label={"subject": "ravi", "attribute": "manager", "value": "Meena"})
    labels = call(memory_module, op="labels", user_id="u1")["labels"]
    assert labels == [{"subject": "ravi", "attribute": "location"}, {"subject": "ravi", "attribute": "manager"}]


def test_bad_request_reports_error_without_crashing(memory_module):
    body = memory_module.handler({"op": "recall", "user_id": "u1", "query": ""}, None)
    assert body["ok"] is False and "query" in body["error"]
