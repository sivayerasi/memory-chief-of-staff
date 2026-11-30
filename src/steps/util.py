import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def now_epoch() -> int:
    return int(datetime.now(UTC).timestamp())


@cache
def load_prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def plain(value):
    """DynamoDB returns Decimal; Step Functions payloads must be plain JSON."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


def slug(value: str, limit: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")[:limit]


def seconds_left(state: dict) -> float | None:
    """Seconds left in this request's time budget (None if the state has no deadline yet)."""
    deadline = state.get("deadline_ms")
    return None if not deadline else deadline / 1000 - time.time()
