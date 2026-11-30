#!/usr/bin/env python3
"""Write docs/evidence/step-functions.md: every state of the deployed state machines with its Retry/Catch.

Usage (with AWS credentials for account 705229834629):  .venv/bin/python scripts/export_state_machines.py
"""
import json
from pathlib import Path

import boto3

REGION = "us-east-1"
MACHINES = ["siva-cos-chat", "siva-cos-sweep"]
OUT = Path(__file__).resolve().parents[1] / "docs" / "evidence" / "step-functions.md"


def walk(states: dict, prefix: str = ""):
    for name, s in states.items():
        yield prefix + name, s
        if s.get("Type") == "Map":
            yield from walk((s.get("ItemProcessor") or s.get("Iterator") or {}).get("States", {}), f"{name} › ")


def main() -> None:
    sfn = boto3.client("stepfunctions", region_name=REGION)
    account = boto3.client("sts").get_caller_identity()["Account"]
    lines = ["# Step Functions orchestration (stretch: Retry/Catch)", "",
             f"Exported from the deployed stack (account {account}, {REGION}).", ""]
    for name in MACHINES:
        arn = f"arn:aws:states:{REGION}:{account}:stateMachine:{name}"
        desc = sfn.describe_state_machine(stateMachineArn=arn)
        asl = json.loads(desc["definition"])
        rows, retries, catches, tasks = [], 0, 0, 0
        for state_name, s in walk(asl["States"]):
            retry = "; ".join(f"{', '.join(r['ErrorEquals'])} ×{r.get('MaxAttempts', 3)}" for r in s.get("Retry", []))
            catch = "; ".join(f"{', '.join(c['ErrorEquals'])} → {c['Next']}" for c in s.get("Catch", []))
            retries += bool(s.get("Retry"))
            catches += bool(s.get("Catch"))
            tasks += s.get("Type") == "Task"
            rows.append(f"| {state_name} | {s['Type']} | {retry or '—'} | {catch or '—'} |")
        lines += [f"## `{name}` ({desc['type']})", "",
                  f"{tasks} Task states · {retries} with Retry · {catches} with Catch", "",
                  "| State | Type | Retry | Catch |", "|---|---|---|---|", *rows, "",
                  "<details><summary>Full definition (ASL)</summary>", "", "```json",
                  json.dumps(asl, indent=2), "```", "", "</details>", ""]
    OUT.write_text("\n".join(lines))
    print(f"written {OUT}")


if __name__ == "__main__":
    main()
