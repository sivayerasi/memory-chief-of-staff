#!/usr/bin/env python3
"""Follow-up concurrency tests after test_concurrency.py failed.

Test 1: one warm-up save creates the database alone, then 5 users save at once
        (no concurrency limit). Shows whether the crash is only at DB creation.
Test 2: reserved concurrency = 1 (one worker), 5 users then 10 users at once.
        Throttled calls are retried with backoff, like the main Lambda would.

Each test uses a fresh database folder on EFS so earlier damage can't interfere.

Run:  .venv/bin/python test_followup.py
"""
import json
import random
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config

REGION = "us-east-1"
EXPECTED_ACCOUNT = "705229834629"
FUNCTION = "siva-cos-spike-memory"
MAX_ATTEMPTS = 12

NAMES = ["Asha", "Bilal", "Chen", "Divya", "Elena", "Farid", "Gita", "Hiro", "Ines", "Jomo"]
CITIES = ["Pune", "Delhi", "Chennai", "Kochi", "Jaipur", "Surat", "Indore", "Nagpur", "Patna", "Goa"]
COLOURS = ["red", "blue", "green", "orange", "purple", "teal", "pink", "brown", "grey", "gold"]
MANAGERS = ["Ravi", "Meena", "Arjun", "Kavya", "Sunil", "Leela", "Vikram", "Nisha", "Omar", "Priya"]

session = boto3.Session(region_name=REGION)  # creds from env (SSO export)
account = session.client("sts").get_caller_identity()["Account"]
if account != EXPECTED_ACCOUNT:
    sys.exit(f"STOP: credentials point to {account}, expected {EXPECTED_ACCOUNT}")

# Built-in retries off so we can count throttles ourselves.
lam = session.client(
    "lambda",
    config=Config(max_pool_connections=50, read_timeout=120, retries={"max_attempts": 1, "mode": "standard"}),
)


def invoke(payload):
    started = time.perf_counter()
    throttles = 0
    for attempt in range(MAX_ATTEMPTS):
        try:
            resp = lam.invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode())
            body = json.loads(resp["Payload"].read())
            if resp.get("FunctionError"):
                body = {"ok": False, "error": body.get("errorMessage", str(body))[:200]}
            break
        except lam.exceptions.TooManyRequestsException:
            throttles += 1
            time.sleep(min(8, 0.25 * 2**attempt) * random.uniform(0.5, 1.5))
        except Exception as exc:
            body = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
            break
    else:
        body = {"ok": False, "error": f"still throttled after {MAX_ATTEMPTS} attempts"}
    body["wall_ms"] = round((time.perf_counter() - started) * 1000)
    body["throttles"] = throttles
    return body


def set_db_path(path):
    """New DB folder + forces every worker to restart."""
    env = lam.get_function_configuration(FunctionName=FUNCTION)["Environment"]["Variables"]
    env["CHROMA_PATH"] = path
    env["COLD_START_NONCE"] = uuid.uuid4().hex
    lam.update_function_configuration(FunctionName=FUNCTION, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION)


def facts_for(i):
    n = NAMES[i]
    return [f"{n}'s office is in {CITIES[i]}", f"{n}'s favourite colour is {COLOURS[i]}", f"{n}'s manager is {MANAGERS[i]}"]


def parallel(jobs):
    started = time.perf_counter()
    with ThreadPoolExecutor(len(jobs)) as pool:
        results = list(pool.map(invoke, jobs))
    return results, round((time.perf_counter() - started) * 1000)


def save_all(prefix, indices, label):
    jobs = [{"op": "save", "user_id": f"{prefix}-u{i}", "text": t} for i in indices for t in facts_for(i)]
    results, total_ms = parallel(jobs)
    ok = sum(r.get("ok", False) for r in results)
    errors = [r["error"] for r in results if not r.get("ok")]
    throttles = sum(r["throttles"] for r in results)
    print(f"  {label}: saved {ok}/{len(jobs)} | throttles retried={throttles} | "
          f"slowest={max(r['wall_ms'] for r in results)} ms | batch total={total_ms} ms")
    for e in sorted(set(errors))[:3]:
        print(f"    error: {e}")
    return ok == len(jobs)


def recall_all(prefix, indices, label):
    jobs = [{"op": "recall", "user_id": f"{prefix}-u{i}", "query": f"Tell me about {NAMES[i]}", "k": 5} for i in indices]
    results, total_ms = parallel(jobs)
    missing = leaked = 0
    errors = []
    for i, r in zip(indices, results):
        if not r.get("ok"):
            errors.append(r["error"])
            missing += 3
            continue
        got = {m["text"] for m in r["result"]["matches"]}
        missing += len(set(facts_for(i)) - got)
        leaked += len(got - set(facts_for(i)))
    print(f"  {label}: missing={missing} leaked={leaked} errors={len(errors)} | "
          f"slowest={max(r['wall_ms'] for r in results)} ms | batch total={total_ms} ms")
    for e in sorted(set(errors))[:3]:
        print(f"    error: {e}")
    return missing == 0 and leaked == 0 and not errors


results = {}
run = uuid.uuid4().hex[:6]
print(f"Account {account} OK. Run id: {run}")

# ---------- Test 1 ----------
print("\n== Test 1: warm-up save first, then 5 users at once (no limit)")
lam.delete_function_concurrency(FunctionName=FUNCTION)
set_db_path(f"/mnt/chroma/db-t1-{run}")
warm = invoke({"op": "save", "user_id": f"{run}-warmup", "text": "warm-up fact"})
print(f"  warm-up save alone: ok={warm.get('ok')} {warm['wall_ms']} ms {warm.get('error', '')}")
p1 = f"{run}-t1"
results["t1_save"] = save_all(p1, range(5), "15 saves at once")
results["t1_recall"] = recall_all(p1, range(5), "recall (warm workers)")
set_db_path(f"/mnt/chroma/db-t1-{run}")
results["t1_disk"] = recall_all(p1, range(5), "recall (fresh workers)")

# ---------- Test 2 ----------
print("\n== Test 2: one worker only (reserved concurrency = 1)")
lam.put_function_concurrency(FunctionName=FUNCTION, ReservedConcurrentExecutions=1)
set_db_path(f"/mnt/chroma/db-t2-{run}")
p2 = f"{run}-t2"
results["t2_save5"] = save_all(p2, range(5), "5 users: 15 saves at once")
results["t2_recall5"] = recall_all(p2, range(5), "5 users: recall")
p3 = f"{run}-t3"
results["t2_save10"] = save_all(p3, range(10), "10 users: 30 saves at once")
results["t2_recall10"] = recall_all(p3, range(10), "10 users: recall")
set_db_path(f"/mnt/chroma/db-t2-{run}")
results["t2_disk"] = recall_all(p3, range(10), "10 users: recall (fresh worker)")

print("\n== RESULT")
for name, keys in [
    ("Test 1: concurrent saves OK after warm-up", ["t1_save"]),
    ("Test 1: all facts recalled (warm + fresh)", ["t1_recall", "t1_disk"]),
    ("Test 2: all saves OK with one worker", ["t2_save5", "t2_save10"]),
    ("Test 2: all facts recalled, none leaked", ["t2_recall5", "t2_recall10", "t2_disk"]),
]:
    print(f"  [{'PASS' if all(results[k] for k in keys) else 'FAIL'}] {name}")
