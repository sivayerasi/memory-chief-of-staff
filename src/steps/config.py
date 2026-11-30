"""Settings read from Lambda environment variables (set by CDK)."""
import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    region: str
    model_id: str
    tasks_table: str
    episodes_table: str
    audit_table: str
    sessions_table: str
    memory_function: str
    sender_email: str
    max_turns: int = 5
    recall_max: int = 5
    followup_window_seconds: int = 86400
    followup_max_total: int = 3
    max_message_chars: int = 2000
    test_mode: bool = False
    chaos_secret_arn: str | None = None


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    return Settings(
        region=env.get("AWS_REGION", "us-east-1"),
        model_id=env["MODEL_ID"],
        tasks_table=env["TASKS_TABLE"],
        episodes_table=env["EPISODES_TABLE"],
        audit_table=env["AUDIT_TABLE"],
        sessions_table=env["SESSIONS_TABLE"],
        memory_function=env["MEMORY_FUNCTION"],
        sender_email=env["SENDER_EMAIL"],
        max_turns=int(env.get("MAX_TURNS", "5")),
        recall_max=int(env.get("RECALL_MAX", "5")),
        followup_window_seconds=int(env.get("FOLLOWUP_WINDOW_SECONDS", "86400")),
        followup_max_total=int(env.get("FOLLOWUP_MAX_TOTAL", "3")),
        test_mode=env.get("TEST_MODE", "false").lower() == "true",
        chaos_secret_arn=env.get("CHAOS_SECRET_ARN") or None,
    )
