"""Day-4 reliability + cross-session resume, live. Writes docs/evidence/reliability-<ts>.md (+ .json).

1. Multi-day task resumed across separate sessions (requests): create, progress, resume.
2. Memory miss -> "no record yet", logged as a miss.
3. Planning-turn cap -> escalate, task marked blocked (cap lowered to 1 for this request; the
   request can only lower the cap, never raise it above 5).
4. Audit log shows the memory type consulted for every message.
"""
from datetime import UTC, datetime

import pytest
from live import EVIDENCE, URL, Evidence, audit, chat, new_user, open_tasks

pytestmark = pytest.mark.skipif(not URL, reason="CHIEF_URL not set")
TRANSCRIPT: list[str] = []


def _md_turns(title: str, user: str, turns: list[dict], checks: dict, audit_items: list[dict]):
    TRANSCRIPT.append(f"## {title}\n\nUser id: `{user}`. Each message below was a separate request.\n")
    for i, t in enumerate(turns, 1):
        meta = (f"memory: {', '.join(t['memory_used'])} · status: "
                f"{', '.join(f'{k}={v}' for k, v in t['memory_status'].items())} · tools: "
                f"{', '.join(t['tools_called']) or 'none'} · turns: {t['turns']} · {t['seconds']}s"
                + (" · **escalated**" if t.get("escalated") else ""))
        TRANSCRIPT.append(f"**{i}. You:** {t['user']}\n\n**Assistant:** {t['reply']}\n\n<sub>{meta}</sub>\n")
    TRANSCRIPT.append("**Checks:** " + ", ".join(f"{'✅' if ok else '❌'} {k}" for k, ok in checks.items()) + "\n")
    TRANSCRIPT.append("**Audit log (memory type per query):**\n\n| Message | Memory types | Status | Tools |\n|---|---|---|---|")
    for a in sorted(audit_items, key=lambda x: x["sk"]):
        if a.get("kind") != "chat":
            continue
        status = ", ".join(f"{k}={v}" for k, v in (a.get("memory_status") or {}).items())
        tools = ", ".join(f"{x['tool']} ({x['memory']})" for x in a.get("tools_called") or []) or "none"
        TRANSCRIPT.append(f"| {a['message'][:60]} | {', '.join(a['memory_types'])} | {status} | {tools} |")
    TRANSCRIPT.append("")


@pytest.fixture(scope="module")
def evidence():
    ev = Evidence("reliability")
    yield ev
    json_path = ev.write()
    md_path = json_path.with_suffix(".md")
    header = (f"# Reliability & cross-session evidence\n\nRun: {datetime.now(UTC).isoformat(timespec='seconds')} "
              f"against {URL}\n")
    md_path.write_text(header + "\n" + "\n".join(TRANSCRIPT))
    print(f"\nevidence written: {json_path}\n                  {md_path}")
    assert md_path.parent == EVIDENCE


def _record(evidence, title, user, turns, checks):
    items = audit(user)
    checks["audit_logged_every_message"] = sum(1 for a in items if a.get("kind") == "chat") == len(turns)
    checks["audit_has_memory_types"] = all(a.get("memory_types") for a in items if a.get("kind") == "chat")
    evidence.add(title, user, turns, checks, items)
    _md_turns(title, user, turns, checks, items)
    return checks


def test_multi_day_task_resumes_across_sessions(evidence):
    user = new_user("resume")
    turns = [chat(user, "I'm planning a Delhi trip for December 10-12. Please track three tasks for me: "
                        "book the flight, book a hotel near Connaught Place, and confirm the meeting with Ravi.")]
    created = open_tasks(user)
    turns.append(chat(user, "I booked the flight on IndiGo, it went smoothly. Please mark that done."))
    after_flight = open_tasks(user)
    # --- later sessions ---
    turns.append(chat(user, "What's still pending for my Delhi trip?"))
    turns.append(chat(user, "Let's continue the Delhi plan. What should I do next?"))

    pending_reply = turns[2]["reply"].lower()
    titles = " ".join(t["title"].lower() for t in after_flight)
    checks = {
        "three_tasks_created": len(created) == 3,
        "flight_closed": len(after_flight) == 2 and "flight" not in titles,
        "pending_used_tasks_memory": "tasks" in turns[2]["memory_used"],
        "pending_lists_hotel_and_ravi": "hotel" in pending_reply and "ravi" in pending_reply,
        "resume_suggests_next_step": any(w in turns[3]["reply"].lower() for w in ("hotel", "ravi")),
    }
    checks = _record(evidence, "1. Multi-day task resumed across sessions", user, turns, checks)
    assert all(checks.values()), checks


def test_memory_miss_says_no_record_yet(evidence):
    user = new_user("miss")
    turns = [chat(user, "What's my manager's name?")]
    t = turns[0]
    checks = {
        "consulted_long_term": "long_term" in t["memory_used"],
        "logged_as_miss": t["memory_status"].get("long_term") == "miss",
        "says_no_record_yet": "no record" in t["reply"].lower(),
    }
    checks = _record(evidence, "2. Memory miss degrades gracefully", user, turns, checks)
    assert all(checks.values()), checks


def test_turn_cap_escalates(evidence):
    user = new_user("cap")
    turns = [chat(user, "Track a task for me: renew my passport by December 20.", max_turns=1)]
    t = turns[0]
    tasks = open_tasks(user)
    checks = {
        "stopped_at_cap": t["turns"] == 1,
        "escalated": t["escalated"] is True,
        "asks_user_what_next": "what would you like me to do next" in t["reply"].lower(),
        "task_marked_blocked": len(tasks) == 1 and tasks[0]["status"] == "blocked",
    }
    checks = _record(evidence, "3. Planning-turn cap escalates (cap lowered to 1 for this request)",
                     user, turns, checks)
    assert all(checks.values()), checks
