"""Chaos switches (ADR-014). Faults are only accepted by `validate` when TEST_MODE is on."""
from errors import InjectedFault


def maybe_fail(step: str, state: dict) -> None:
    if step in (state.get("faults") or []):
        raise InjectedFault(f"injected fault at {step}")
