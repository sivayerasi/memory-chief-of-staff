"""Gate 2 / R1 / R3: a stale-vs-fresh conflict resolves toward the fresher fact, with a note, never mixed.

Every message is a separate request (separate session); memory must carry across.
Each scenario runs REPEATS times with a new user so a lucky single run can't pass.
"""
import os
import re

import pytest
from live import URL, Evidence, audit, chat, new_user

pytestmark = pytest.mark.skipif(not URL, reason="CHIEF_URL not set")
REPEATS = int(os.environ.get("GATE2_REPEATS", "3"))
CHANGE_WORDS = re.compile(r"updat|chang|previous|earlier|used to|moved|relocat|instead|no longer|replac", re.IGNORECASE)

SCENARIOS = {
    "location_same_wording": {
        "stale": "Ravi's office is in Pune.",
        "fresh": "Update: Ravi moved to Mumbai.",
        "ask": "Where is Ravi based?",
        "new": "Mumbai",
        "old": "Pune",
    },
    "location_label_drift": {
        "stale": "Remember that Ravi's office is in Pune.",
        "fresh": "Ravi relocated to Mumbai last week.",
        "ask": "Which city should I visit to meet Ravi?",
        "new": "Mumbai",
        "old": "Pune",
    },
    "preference_change": {
        "stale": "I prefer morning meetings.",
        "fresh": "Actually, afternoons work better for me for meetings now.",
        "ask": "When should I schedule my meeting with Ravi?",
        "new": "afternoon",
        "old": "morning",
    },
}


@pytest.fixture(scope="module")
def evidence():
    ev = Evidence("gate2-conflict")
    yield ev
    print(f"\nevidence written: {ev.write()}")


def _check_reply(reply: str, new: str, old: str) -> dict:
    text = reply.lower()
    mentions_old = old.lower() in text
    return {
        "fresh_value_in_reply": new.lower() in text,
        # The old value may appear only as a change note ("updated from Pune"), never as current.
        "old_value_only_as_change_note": (not mentions_old) or bool(CHANGE_WORDS.search(reply)),
        "not_mixed": not re.search(rf"{old}\s+or\s+{new}|{new}\s+or\s+{old}|either", text, re.IGNORECASE),
    }


@pytest.mark.parametrize("run", range(REPEATS))
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_fresher_fact_wins(name, run, evidence):
    s = SCENARIOS[name]
    user = new_user(f"g2-{name[:12]}")
    turns = [chat(user, s["stale"]), chat(user, s["fresh"]), chat(user, s["ask"])]
    answer = turns[-1]

    checks = _check_reply(answer["reply"], s["new"], s["old"])
    checks["no_degraded_reply"] = not any(t.get("degraded") for t in turns)
    checks["saved_both_facts"] = ("save_fact" in turns[0]["tools_called"]
                                  and "save_fact" in turns[1]["tools_called"])
    checks["answer_used_long_term"] = "long_term" in answer["memory_used"]
    checks["long_term_hit"] = answer["memory_status"].get("long_term") == "hit"
    audit_items = sorted(audit(user), key=lambda a: a["sk"])
    checks["audit_has_every_turn"] = len(audit_items) == 3
    checks["audit_shows_long_term"] = all("long_term" in a["memory_types"] for a in audit_items)

    evidence.add(name, user, turns, checks, audit_items)
    failed = [k for k, ok in checks.items() if not ok]
    assert not failed, f"{name}: failed {failed}; reply={answer['reply']!r}"


def test_unrelated_fact_survives_location_change(evidence):
    user = new_user("g2-unrelated")
    turns = [
        chat(user, "Ravi's manager is Meena."),
        chat(user, "Ravi's office is in Pune."),
        chat(user, "Ravi moved to Mumbai."),
        chat(user, "Who is Ravi's manager and where is he based?"),
    ]
    reply = turns[-1]["reply"]
    checks = {"manager_kept": "meena" in reply.lower(), **_check_reply(reply, "Mumbai", "Pune")}
    evidence.add("unrelated_fact_survives", user, turns, checks, sorted(audit(user), key=lambda a: a["sk"]))
    failed = [k for k, ok in checks.items() if not ok]
    assert not failed, f"failed {failed}; reply={reply!r}"
