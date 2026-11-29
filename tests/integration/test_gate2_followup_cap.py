"""Gate 2 / R3 / R4: proactive follow-ups respect the frequency cap (no nagging).

Enabled in build step 4 once the sweep claims tasks and sends email (ADR-004).
Plan:
  1. Create a due task for a test user.
  2. Start the sweep twice at the same time  -> exactly 1 follow-up for that task.
  3. Start it again inside the cap window     -> 0 new follow-ups ("skipped: cap_reached").
  4. After FOLLOWUP_MAX_TOTAL follow-ups       -> no more, ever.
"""
import pytest
from live import URL

pytestmark = [
    pytest.mark.skipif(not URL, reason="CHIEF_URL not set"),
    pytest.mark.skip(reason="follow-up sweep not implemented yet (build step 4)"),
]


def test_concurrent_sweeps_send_one_followup():
    raise NotImplementedError


def test_second_sweep_inside_window_is_capped():
    raise NotImplementedError


def test_total_cap_stops_followups():
    raise NotImplementedError
