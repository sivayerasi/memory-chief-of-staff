#!/usr/bin/env python3
"""Spike test: save a fact, force a cold start, recall it, and time it.

Run:  .venv/bin/python test_persistence.py
"""
import json
import sys
import time
import uuid

import boto3

PROFILE = "infinitra-build"
REGION = "us-east-1"
EXPECTED_ACCOUNT = "705229834629"
FUNCTION = "siva-cos-spike-memory"
TARGET_MS = 2000
USER = f"spike-{uuid.uuid4().hex[:6]}"

session = boto3.Session(region_name=REGION)  # creds from env (SSO export)
account = session.client("sts").get_caller_identity()["Account"]
if account != EXPECTED_ACCOUNT:
    sys.exit(f"STOP: credentials point to {account}, expected {EXPECTED_ACCOUNT}")

lam = session.client("lambda")


def invoke(payload):
    started = time.perf_counter()
    resp = lam.invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode())
    wall_ms = round((time.perf_counter() - started) * 1000)
    body = json.loads(resp["Payload"].read())
    if resp.get("FunctionError"):
        sys.exit(f"Lambda error: {body}")
    body["wall_ms"] = wall_ms
    return body


def force_cold_start():
    """Changing an env var makes Lambda throw away all warm workers."""
    env = lam.get_function_configuration(FunctionName=FUNCTION)["Environment"]["Variables"]
    env["COLD_START_NONCE"] = uuid.uuid4().hex
    lam.update_function_configuration(FunctionName=FUNCTION, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION)


def show(label, body):
    print(f"\n== {label}")
    print(json.dumps(body, indent=2))


print(f"Account {account} OK. Test user: {USER}")

saved = invoke({"op": "save", "user_id": USER, "text": "Ravi moved to Mumbai"})
show("1. save", saved)

print("\n== 2. forcing a cold start (all workers discarded)...")
force_cold_start()

cold = invoke({"op": "recall", "user_id": USER, "query": "Where is Ravi?"})
show("3. recall after cold start", cold)

warm = invoke({"op": "recall", "user_id": USER, "query": "Where is Ravi?"})
show("4. recall again (warm)", warm)

miss = invoke({"op": "recall", "user_id": f"{USER}-nobody", "query": "Ravi's phone number"})
show("5. recall for a user with no facts", miss)

survived = any("Mumbai" in m["text"] for m in cold["result"].get("matches", []))
checks = [
    ("Fact survived the cold start", survived and cold["cold_start"]),
    (f"Cold recall under {TARGET_MS} ms (wall {cold['wall_ms']} ms)", cold["wall_ms"] < TARGET_MS),
    (f"Warm recall under {TARGET_MS} ms (wall {warm['wall_ms']} ms)", warm["wall_ms"] < TARGET_MS),
    ("Empty memory says 'no record yet'", miss["result"].get("note") == "no record yet"),
]

print("\n== RESULT")
for name, ok in checks:
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
