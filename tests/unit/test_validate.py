import dataclasses

import pytest
from actions import validate
from errors import InvalidInput


def test_valid_input_initialises_state(deps):
    state = validate.run({"user_id": "siva", "message": "  hello  "}, deps)
    assert state["user_id"] == "siva"
    assert state["message"] == "hello"
    assert state["turns"] == 0 and state["done"] is False
    assert state["request_id"] and state["received_at"]


@pytest.mark.parametrize(
    "payload",
    [
        {"user_id": "", "message": "hi"},
        {"user_id": "bad id with spaces", "message": "hi"},
        {"user_id": "x" * 65, "message": "hi"},
        {"user_id": "siva", "message": "   "},
        {"user_id": "siva"},
    ],
)
def test_invalid_input_rejected(deps, payload):
    with pytest.raises(InvalidInput):
        validate.run(payload, deps)


def test_message_too_long_rejected(deps):
    with pytest.raises(InvalidInput):
        validate.run({"user_id": "siva", "message": "x" * 2001}, deps)


def test_faults_ignored_outside_test_mode(deps):
    state = validate.run({"user_id": "siva", "message": "hi", "faults": ["route"]}, deps)
    assert state["faults"] == []


def test_faults_accepted_in_test_mode(deps):
    deps.settings = dataclasses.replace(deps.settings, test_mode=True)
    state = validate.run({"user_id": "siva", "message": "hi", "faults": ["route", "bogus"]}, deps)
    assert state["faults"] == ["route"]


@pytest.mark.parametrize("requested, expected", [(None, 5), (1, 1), (3, 3), (5, 5), (50, 5), (0, 5), (-1, 5),
                                                 ("1", 5), (True, 5)])
def test_request_can_only_lower_turn_cap(deps, requested, expected):
    payload = {"user_id": "siva", "message": "hi"}
    if requested is not None:
        payload["max_turns"] = requested
    assert validate.run(payload, deps)["max_turns"] == expected
