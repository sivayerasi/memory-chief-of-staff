from datetime import UTC, datetime
from functools import cache
from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@cache
def load_prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")
