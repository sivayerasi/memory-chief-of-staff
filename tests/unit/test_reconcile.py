"""Fresher-fact reconciliation (ADR-003), pure logic."""
from reconcile import format_facts, reconcile


def m(fid, text, saved_at, subject="ravi", attribute="location", value="", status="active", **meta):
    return {"id": fid, "text": text,
            "metadata": {"subject": subject, "attribute": attribute, "value": value,
                         "saved_at": saved_at, "status": status, **meta}}


def test_fresher_fact_wins_and_stale_becomes_note():
    facts = reconcile([
        m("a", "Ravi's office is in Pune", "2026-11-27T09:00:00.000+00:00", value="Pune", status="superseded"),
        m("b", "Ravi moved to Mumbai", "2026-11-29T10:15:00.000+00:00", value="Mumbai"),
    ])
    assert len(facts) == 1
    assert facts[0]["current"] == "Ravi moved to Mumbai"
    assert [c["value"] for c in facts[0]["changed_from"]] == ["Pune"]


def test_order_of_matches_does_not_matter():
    stale = m("a", "Ravi's office is in Pune", "2026-11-27T09:00:00.000+00:00")
    fresh = m("b", "Ravi moved to Mumbai", "2026-11-29T10:15:00.000+00:00")
    assert reconcile([fresh, stale])[0]["current"] == reconcile([stale, fresh])[0]["current"]


def test_previous_value_note_when_stale_fact_not_in_results():
    facts = reconcile([m("b", "Ravi moved to Mumbai", "2026-11-29T10:15:00.000+00:00",
                         previous_value="Pune", previous_saved_at="2026-11-27T09:00:00.000+00:00")])
    assert facts[0]["changed_from"][0]["value"] == "Pune"


def test_label_drift_safety_net_flags_newer_fact():
    facts = reconcile([
        m("a", "Ravi's office is in Pune", "2026-11-27T09:00:00.000+00:00", attribute="office_city"),
        m("b", "Ravi is now based in Mumbai", "2026-11-29T10:15:00.000+00:00", attribute="location"),
    ])
    by_text = {f["current"]: f for f in facts}
    assert by_text["Ravi is now based in Mumbai"]["possible_conflict_with"] == ["Ravi's office is in Pune"]
    assert by_text["Ravi's office is in Pune"]["superseded_hint"] == "Ravi is now based in Mumbai"
    assert facts[0]["current"] == "Ravi is now based in Mumbai"  # newest first


def test_unrelated_attributes_are_not_conflicts():
    facts = reconcile([
        m("a", "Ravi's manager is Meena", "2026-11-28T09:00:00.000+00:00", attribute="manager"),
        m("b", "Ravi moved to Mumbai", "2026-11-29T10:15:00.000+00:00", attribute="location"),
    ])
    assert all(not f["possible_conflict_with"] for f in facts)


def test_same_timestamp_is_deterministic():
    ts = "2026-11-29T10:15:00.000+00:00"
    a = reconcile([m("a", "Pune", ts), m("b", "Mumbai", ts)])
    b = reconcile([m("b", "Mumbai", ts), m("a", "Pune", ts)])
    assert a[0]["current"] == b[0]["current"]


def test_format_marks_current_and_change():
    text = format_facts(reconcile([
        m("a", "Ravi's office is in Pune", "2026-11-27T09:00:00.000+00:00", value="Pune"),
        m("b", "Ravi moved to Mumbai", "2026-11-29T10:15:00.000+00:00", value="Mumbai"),
    ]))
    assert "CURRENT: Ravi moved to Mumbai" in text
    assert "CHANGED FROM: Ravi's office is in Pune" in text
    assert text.index("Mumbai") < text.index("Pune")
