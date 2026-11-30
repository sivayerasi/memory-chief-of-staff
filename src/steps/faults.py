"""Chaos switches (ADR-014).

A request (chat or sweep) may ask for faults to be injected at named steps, but only if it
carries the chaos token, a random secret in AWS Secrets Manager that only account users can
read. Without it, `faults` is ignored. The token is removed from the state immediately.
TEST_MODE (local/unit tests) accepts faults without a token.
"""
import hmac
import time

from errors import InjectedFault

CHAT_FAULTS = {"route", "fetch_memory", "memory_lambda", "agent_turn", "guard", "audit"}
TOOL_FAULTS = {f"tool:{t}" for t in ("recall_facts", "save_fact", "recall_episodes", "store_episode",
                                      "list_open_tasks", "create_task", "complete_task")}
SWEEP_FAULTS = {"list_due_tasks", "claim_task", "group_by_user", "send_digest", "audit_sweep"}

TOKEN_TTL_SECONDS = 30  # short, so a rotated token takes effect quickly even on warm workers
_token_cache: dict[str, tuple[str, float]] = {}


def _chaos_token(deps) -> str | None:
    arn = getattr(deps.settings, "chaos_secret_arn", None)
    if not arn:
        return None
    cached = _token_cache.get(arn)
    if cached is None or time.monotonic() - cached[1] > TOKEN_TTL_SECONDS:
        value = deps.secrets.get_secret_value(SecretId=arn)["SecretString"]
        cached = _token_cache[arn] = (value, time.monotonic())
    return cached[0]


def accept_faults(state: dict, deps, allowed: set[str]) -> list[str]:
    """Return the faults this request may inject, and strip the token from the state."""
    supplied = str(state.pop("chaos_token", "") or "")
    requested = state.get("faults") or []
    if not isinstance(requested, list) or not requested:
        return []
    authorised = deps.settings.test_mode
    if not authorised and supplied:
        expected = _chaos_token(deps)
        authorised = bool(expected) and hmac.compare_digest(supplied, expected)
    return [f for f in requested if isinstance(f, str) and f in allowed] if authorised else []


def maybe_fail(step: str, state: dict) -> None:
    if step in (state.get("faults") or []):
        raise InjectedFault(f"injected fault at {step}")
