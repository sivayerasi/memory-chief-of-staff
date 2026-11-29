#!/usr/bin/env python3
"""Spike test: many users saving and recalling facts at the same time.

Rounds:
  1. 5 users x 3 facts, all saved at the same moment, then recalled in parallel.
  2. 10 users x 3 facts, same again.
  3. Force a cold start and recall everyone again with fresh workers.
     If round 3 finds facts that rounds 1-2 missed, the data was on disk
     but warm workers had a stale in-memory copy.

Run:  .venv/bin/python test_concurrency.py
"""
import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config

REGION = "us-east-1"
EXPECTED_ACCOUNT = "705229834629"
FUNCTION = "siva-cos-spike-memory"
RUN = uuid.uuid4().hex[:6]

NAMES = ["Asha", "Bilal", "Chen", "Divya", "Elena", "Farid", "Gita", "Hiro", "Ines", "Jomo"]
CITIES = ["Pune", "Delhi", "Chennai", "Kochi", "Jaipur", "Surat", "Indore", "Nagpur", "Patna", "Goa"]
COLOURS = ["red", "blue", "green", "orange", "purple", "teal", "pink", "brown", "grey", "gold"]
MANAGERS = ["Ravi", "Meena", "Arjun", "Kavya", "Sunil", "Leela", "Vikram", "Nisha", "Omar", "Priya"]

session = boto3.Session(region_name=REGION)  # creds from env (SSO export)
account = session.client("sts").get_caller_identity()["Account"]
if account != EXPECTED_ACCOUNT:
    sys.exit(f"STOP: credentials point to {account}, expected {EXPECTED_ACCOUNT}")

lam = session.client("lambda", config=Config(max_pool_connections=50, read_timeout=120))


def invoke(payload):
    started = time.perf_counter()
    try:
        resp = lam.invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode())
        body = json.loads(resp["Payload"].read())
        if resp.get("FunctionError"):
            body = {"ok": False, "error": body.get("errorMessage", str(body))[:200]}
    except Exception as exc:  # throttles, timeouts, network
        body = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
    body["wall_ms"] = round((time.perf_counter() - started) * 1000)
    return body


def force_cold_start():
    env = lam.get_function_configuration(FunctionName=FUNCTION)["Environment"]["Variables"]
    env["COLD_START_NONCE"] = uuid.uuid4().hex
    lam.update_function_configuration(FunctionName=FUNCTION, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION)


def facts_for(i):
    n = NAMES[i]
    return [
        f"{n}'s office is in {CITIES[i]}",
        f"{n}'s favourite colour is {COLOURS[i]}",
        f"{n}'s manager is {MANAGERS[i]}",
    ]


def user_id(i):
    return f"{RUN}-u{i}"


def recall_all(indices, label):
    """Recall each user's facts in parallel and check completeness and isolation."""
    jobs = [
        {"op": "recall", "user_id": user_id(i), "query": f"Tell me about {NAMES[i]}", "k": 5}
        for i in indices
    ]
    with ThreadPoolExecutor(len(jobs)) as pool:
        results = list(pool.map(invoke, jobs))

    missing, leaked, errors = 0, 0, []
    for i, body in zip(indices, results):
        if not body.get("ok"):
            errors.append(body["error"])
            missing += 3
            continue
        got = {m["text"] for m in body["result"]["matches"]}
        expected = set(facts_for(i))
        missing += len(expected - got)
        leaked += len(got - expected)
    slowest = max(b["wall_ms"] for b in results)
    print(f"  {label}: missing={missing} leaked={leaked} errors={len(errors)} slowest={slowest} ms")
    for e in errors[:3]:
        print(f"    error: {e}")
    return {"missing": missing, "leaked": leaked, "errors": len(errors)}


def save_round(indices, label):
    jobs = [
        {"op": "save", "user_id": user_id(i), "text": text}
        for i in indices
        for text in facts_for(i)
    ]
    with ThreadPoolExecutor(len(jobs)) as pool:
        results = list(pool.map(invoke, jobs))
    ok = sum(1 for r in results if r.get("ok"))
    cold = sum(1 for r in results if r.get("cold_start"))
    errors = [r["error"] for r in results if not r.get("ok")]
    slowest = max(r["wall_ms"] for r in results)
    print(f"  {label}: saved {ok}/{len(jobs)} at once, new workers={cold}, slowest={slowest} ms")
    for e in errors[:3]:
        print(f"    error: {e}")
    return {"saved": ok, "total": len(jobs), "errors": len(errors)}


print(f"Account {account} OK. Run id: {RUN}")
print("\nForcing a cold start so every round starts with fresh workers...")
force_cold_start()

summary = {}

print("\n== Round 1: 5 users at once")
r1 = list(range(5))
summary["r1_save"] = save_round(r1, "save")
summary["r1_recall_a"] = recall_all(r1, "recall pass A")
summary["r1_recall_b"] = recall_all(r1, "recall pass B")

print("\n== Round 2: 10 more users at once (30 saves)")
r2 = list(range(10))
# Round 2 uses new ids so it does not overlap with round 1 data.
RUN_R1 = RUN
RUN = f"{RUN_R1}r2"
summary["r2_save"] = save_round(r2, "save")
summary["r2_recall"] = recall_all(r2, "recall")

print("\n== Round 3: fresh workers read everything from EFS")
force_cold_start()
summary["r3_recall_r2"] = recall_all(r2, "round-2 users")
RUN = RUN_R1
summary["r3_recall_r1"] = recall_all(r1, "round-1 users")

count = invoke({"op": "count"})
print(f"\nTotal facts stored in this collection (all runs): {count.get('result', {}).get('count')}")

print("\n== RESULT")
saves_ok = all(v["errors"] == 0 and v["saved"] == v["total"] for k, v in summary.items() if k.endswith("save"))
warm_ok = all(summary[k]["missing"] == 0 and summary[k]["errors"] == 0
              for k in ("r1_recall_a", "r1_recall_b", "r2_recall"))
disk_ok = all(summary[k]["missing"] == 0 and summary[k]["errors"] == 0
              for k in ("r3_recall_r1", "r3_recall_r2"))
no_leak = all(v.get("leaked", 0) == 0 for v in summary.values())
for name, ok in [
    ("All concurrent saves succeeded", saves_ok),
    ("Warm workers see facts saved by other workers", warm_ok),
    ("Fresh workers find every fact on EFS (nothing lost)", disk_ok),
    ("No user saw another user's facts", no_leak),
]:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
