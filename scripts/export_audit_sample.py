#!/usr/bin/env python3
"""Export real audit-log records from DynamoDB into docs/evidence/audit-log-sample.json.

Picks the users from the latest evidence runs (reliability, chaos, follow-up cap) so the sample shows:
which memory was used per question, a memory miss, an escalation, a failed request, and the follow-up cap.

Usage (AWS credentials for account 705229834629):
    eval "$(aws configure export-credentials --profile infinitra-build --format env)"
    .venv/bin/python scripts/export_audit_sample.py
"""
import glob
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Key

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "evidence"
TABLE = "siva-cos-audit"
REGION = "us-east-1"
EXPECTED_ACCOUNT = "705229834629"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def latest(pattern: str) -> dict:
    return json.loads(Path(max(glob.glob(str(EVIDENCE / pattern)))).read_text())


def plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, str):
        return EMAIL.sub("<email masked>", value)   # no real addresses in published samples
    return value


def records(table, user_id: str, kinds: tuple[str, ...] | None = None) -> list[dict]:
    items = table.query(KeyConditionExpression=Key("user_id").eq(user_id))["Items"]
    items = [plain(i) for i in sorted(items, key=lambda i: i["sk"]) if not kinds or i.get("kind") in kinds]
    for item in items:
        item.pop("sk", None)
    return items


def main() -> None:
    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    if account != EXPECTED_ACCOUNT:
        raise SystemExit(f"STOP: credentials point to {account}, expected {EXPECTED_ACCOUNT}")
    table = boto3.resource("dynamodb", region_name=REGION).Table(TABLE)

    reliability = {r["scenario"][:2]: r for r in latest("reliability-*.json")["records"]}
    chaos = latest("chaos-*.json")["records"]
    cap = {r["scenario"]: r for r in latest("gate2-followup-cap-*.json")["records"]}
    conflict = latest("gate2-conflict-*.json")["records"][0]

    failed_user = next(r["user_id"] for r in chaos if r["scenario"] == "chat fault=agent_turn")
    sample = {
        "about": "Real audit-log records from the deployed stack (DynamoDB table siva-cos-audit). One row per chat message "
                 "or follow-up decision. Test users only; email addresses are masked.",
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "examples": [
            {"title": "Memory type consulted per question, and the tools used (multi-day task resumed across sessions)",
             "user_id": reliability["1."]["user_id"],
             "records": records(table, reliability["1."]["user_id"], ("chat",))},
            {"title": "Fresher fact wins: save, update, then recall (long_term memory, hit)",
             "user_id": conflict["user_id"],
             "records": records(table, conflict["user_id"], ("chat",))},
            {"title": "Memory miss: nothing stored, so the answer is 'no record yet'",
             "user_id": reliability["2."]["user_id"],
             "records": records(table, reliability["2."]["user_id"], ("chat",))},
            {"title": "Planning-turn cap: escalated, and the task was marked blocked",
             "user_id": reliability["3."]["user_id"],
             "records": records(table, reliability["3."]["user_id"], ("chat",))},
            {"title": "A request that failed inside the workflow is still logged (chaos test: agent turn broken on purpose)",
             "user_id": failed_user,
             "records": records(table, failed_user, ("chat_failed",))},
            {"title": "Follow-up cap: every claim, skip and email for one task",
             "user_id": cap["two_concurrent_sweeps"]["user_id"],
             "records": records(table, cap["two_concurrent_sweeps"]["user_id"], ("followup_claim", "followup_email"))},
            {"title": "Follow-up total cap: three emails, then the fourth attempt is skipped (total_cap)",
             "user_id": cap["total_cap"]["user_id"],
             "records": records(table, cap["total_cap"]["user_id"], ("followup_claim", "followup_email"))},
        ],
    }
    out = EVIDENCE / "audit-log-sample.json"
    out.write_text(json.dumps(sample, indent=2, ensure_ascii=False) + "\n")
    total = sum(len(e["records"]) for e in sample["examples"])
    print(f"written {out.relative_to(ROOT)}: {len(sample['examples'])} examples, {total} records")
    for e in sample["examples"]:
        print(f"  {len(e['records']):>2} records  {e['title'][:80]}")


if __name__ == "__main__":
    main()
