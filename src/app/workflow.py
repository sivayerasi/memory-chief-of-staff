"""The two workflows, run as plain Python inside the Lambdas (ADR-018).

Chat:   validate → route → fetch_memory → agent_turn (repeat, ≤ cap) → [escalate] → guard → audit → reply
Sweep:  list_due_tasks → claim_task (each) → group_by_user → send_digest (each) → audit_sweep

Same rules as before:
- one retry for a busy memory Lambda on every step
- any failed step is logged (audit_failure / audit_sweep_failure) and answered honestly, never a crash
- the planning loop stops at the turn cap (default 5), and now also when the request's time budget runs low
"""
import copy
import json
import time

from agent import agent_turn, fetch_memory, route
from audit import DEGRADED_REPLY, audit, audit_failure
from common import InvalidInput, MemoryBusy, seconds_left
from followups import (
    audit_sweep,
    audit_sweep_failure,
    claim_task,
    group_by_user,
    list_due_tasks,
    send_digest,
)
from guardrails import escalate, guard, validate

AGENT_TURN_MIN_SECONDS = 8.0   # don't start another Claude turn with less than this left (one call can take ~12 s)
MEMORY_RETRY_PAUSE = 1.0
INVALID_REPLY = "Invalid input. Please send a user id and a message."


def reply(state: dict, deps) -> dict:
    """Shape the final response for the page."""
    route_info = state.get("route") or {}
    memory = state.get("memory") or {}
    return {
        "request_id": state["request_id"],
        "reply": state.get("answer", ""),
        "memory_used": route_info.get("memory", []),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "route_reason": route_info.get("reason", ""),
        "tools_called": [t["tool"] for t in state.get("tools_called", [])],
        "turns": int(state.get("turns", 0)),
        "escalated": bool(state.get("escalated", False)),
    }


# Step name -> function. Dispatching by name lets tests replace one step and lets _run_step retry any of them.
ACTIONS = {
    # chat
    "validate": validate,
    "route": route,
    "fetch_memory": fetch_memory,
    "agent_turn": agent_turn,
    "escalate": escalate,
    "guard": guard,
    "audit": audit,
    "reply": reply,
    "audit_failure": audit_failure,
    # follow-up sweep
    "list_due_tasks": list_due_tasks,
    "claim_task": claim_task,
    "group_by_user": group_by_user,
    "send_digest": send_digest,
    "audit_sweep": audit_sweep,
    "audit_sweep_failure": audit_sweep_failure,
}


def _error(exc: Exception) -> dict:
    return {"Error": type(exc).__name__, "Cause": json.dumps({"errorMessage": str(exc)})}


def _time_left(state: dict) -> float:
    left = seconds_left(state)
    return float("inf") if left is None else left


def _run_step(name: str, state: dict, deps) -> dict:
    """Run one step. Gives the Claude client this request's time budget, and retries once if memory is busy."""
    if hasattr(deps.bedrock, "set_deadline"):
        deps.bedrock.set_deadline(seconds_left(state))
    snapshot = copy.deepcopy(state)
    try:
        return ACTIONS[name](state, deps)
    except MemoryBusy:
        time.sleep(MEMORY_RETRY_PAUSE)
        return ACTIONS[name](snapshot, deps)


def _chat_failed(state: dict, exc: Exception, deps) -> dict:
    """Failure path: log it (so no request goes unlogged) and reply honestly."""
    try:
        return ACTIONS["audit_failure"]({**state, "error": _error(exc)}, deps)
    except Exception:  # noqa: BLE001 - last resort: still answer
        return {"reply": DEGRADED_REPLY, "degraded": True, "error": type(exc).__name__}


def run_chat(payload: dict, deps) -> dict:
    try:
        state = ACTIONS["validate"](dict(payload), deps)
    except InvalidInput as exc:
        return {"reply": INVALID_REPLY, "invalid": True, "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return _chat_failed({}, exc, deps)

    try:
        state = _run_step("route", state, deps)
        state = _run_step("fetch_memory", state, deps)
        while True:
            if _time_left(state) < AGENT_TURN_MIN_SECONDS:
                state["out_of_time"] = True
                state = _run_step("escalate", state, deps)
                break
            state = _run_step("agent_turn", state, deps)
            if state.get("done"):
                break
            if int(state.get("turns", 0)) >= int(state.get("max_turns", deps.settings.max_turns)):
                state = _run_step("escalate", state, deps)
                break
        state = _run_step("guard", state, deps)
        state = _run_step("audit", state, deps)
        return _run_step("reply", state, deps)
    except Exception as exc:  # noqa: BLE001 - every failure ends in an honest, logged reply
        return _chat_failed(state, exc, deps)


def run_sweep(payload: dict, deps) -> dict:
    state = dict(payload)
    try:
        state = ACTIONS["list_due_tasks"](state, deps)
        state["claims"] = []
        for task in state["tasks"]:
            state["claims"].append(ACTIONS["claim_task"](task, deps))
        state = ACTIONS["group_by_user"](state, deps)
        state["sent"] = []
        for digest in state["digests"]:
            state["sent"].append(ACTIONS["send_digest"](digest, deps))
        return ACTIONS["audit_sweep"](state, deps)
    except Exception as exc:  # noqa: BLE001 - log the failure; the run ends cleanly
        try:
            summary = ACTIONS["audit_sweep_failure"]({**state, "error": _error(exc)}, deps)
            return {**summary, "logged": True}
        except Exception:  # noqa: BLE001
            return {"failed": True, "logged": False, "error": type(exc).__name__}
