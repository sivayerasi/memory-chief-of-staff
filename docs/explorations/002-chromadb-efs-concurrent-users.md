# Exploration: ChromaDB on EFS with many users at once

> **Note:** the experiment's test scripts are in `docs/explorations/scripts/`. The rest of the experiment code (`spike/efs-chroma/`: CDK stack and Lambda) was removed from the tree after Explore and is preserved in git history: `git show 3242c2e:spike/efs-chroma/<file>`, or `git checkout 3242c2e -- spike` to restore it.

## Hypothesis Card

| | Predicted | Actual |
|---|---|---|
| **Hypothesis** | We believe ChromaDB on EFS handles 5 users saving and recalling at the same time without errors or lost facts. | False as built. True with a warm-up first, or with one worker at a time. |
| **Success signal** | 5 users x 3 facts saved concurrently (15) all stored, each user recalls all and only their own, zero errors. Repeat at 10 users. | First run: 0/15 and 0/30 saved. Follow-ups: 15/15 and 30/30 saved, 0 missing, 0 leaked. |
| **Kill criteria** | Missing facts, lock errors, or cross-user leakage → retest with reserved concurrency = 1. | Hit on the first run ("database is locked", timeouts). The planned fallback passed. |
| **Riskiest assumption** | Several Lambda workers can write to the same ChromaDB (SQLite) on EFS at once and see each other's writes. | Partly wrong. Many workers creating the DB at once deadlocks. After creation, concurrent writes work but are slow. |
| **Timebox** | 1.5 h | About 1 h |

**Verdict**: PIVOT, with the workaround proven. Unrestricted concurrency is unsafe. A single writer (reserved concurrency 1) with client retries is correct for 5 and 10 users.

## What Was Built

- `spike/efs-chroma/test_concurrency.py`: 5 then 10 users saving at once, then recall from warm and fresh workers.
- `spike/efs-chroma/test_followup.py`: Test 1 (warm-up save, then unlimited concurrency) and Test 2 (reserved concurrency 1 with throttle retries and backoff). Each test uses its own DB folder on EFS.
- Same stack as exploration 001 (`SivaCosSpikeEfsChroma`). No image change.

## Evidence

**Run A: fresh DB, unlimited workers** (`test_concurrency.py`, run 9efb00)

| Step | Result |
|---|---|
| 15 saves at once (5 users) | 0/15. All hit the 60 s Lambda timeout. |
| Recall | `database is locked (code 5)`, then `'RustBindingsAPI' object has no attribute 'bindings'` |
| 30 saves at once (10 users) | 0/30. Timeouts. |
| Facts stored at the end | 0 |

**Run B: follow-ups** (`test_followup.py`, run cb9daa)

| Test | Saves | Throttles retried | Slowest save | Recall missing / leaked | Slowest recall |
|---|---|---|---|---|---|
| 1: warm-up first, 5 users, unlimited | 15/15 | 0 | 26.7 s | 0 / 0 | 1.9 s warm, 6.3 s fresh |
| 2: 1 worker, 5 users | 15/15 | 66 | 30.3 s | 0 / 0 | 4.1 s |
| 2: 1 worker, 10 users | 30/30 | 149 | 37.5 s | 0 / 0 | 10.5 s (10.7 s fresh) |

## What Worked

- Reserved concurrency 1 serialises all ChromaDB access. No locks, no lost facts, no leaks at 10 users.
- Client-side retry with exponential backoff and jitter absorbs throttling (up to 149 retries, all succeeded).
- Per-user filtering held under every load. Zero leaked facts in all runs.
- Facts survive fresh workers in every passing test.

## What Didn't Work

- Many workers creating a new ChromaDB on EFS at the same moment deadlocks. Nothing was saved.
- After a lock error, the cached Chroma client in that worker is broken for every later call. The handler must drop and rebuild the client on error.
- Burst latency is high. A 30-save burst means the last save waits about 37 s.

## Surprises

- Test 1 passed after a single warm-up save, so DB creation is the main deadlock point. Contention remains (26.7 s slowest), and one passing run doesn't prove it's safe.
- Lambda throttles extra synchronous calls immediately ("TooManyRequests") and does not queue them. The caller must retry.

## Carry Forward

**Validated patterns** (treat as constraints in Define):
- Memory Lambda reserved concurrency = 1 (single writer to ChromaDB on EFS).
- The main Lambda calls the memory Lambda with retry, exponential backoff and jitter on `TooManyRequestsException`.
- Create the ChromaDB collection once at deploy time or first run, before real traffic.
- Handler resets the Chroma client after any exception.

**Discovered constraints**:
- API Gateway HTTP API waits at most 30 s for a reply. A 37 s burst save would fail the web request. Keep memory calls few per user message (1–2), not 3+.
- Throughput is roughly 1 memory operation per 0.5–1 s when serialised.

**Risks identified**:
- The stretch "load depth" item (5+ concurrent users): fine if each message makes 1–2 memory calls. Bursts above ~20 memory calls risk the 30 s API limit.
- Reserved concurrency 1 takes 1 from the account's 400 unreserved pool (shared account, negligible).

**Open questions**:
- Should saves go through a queue (SQS FIFO → single consumer) to avoid caller-side retries and API timeouts? It adds a service, but makes writes asynchronous.
- Batch multiple facts into one `save` call to cut the number of calls?

## Decision

Pivot to single-writer design (reserved concurrency 1 + caller retries + client reset). Graduate to Define with these constraints. Re-run a 5-user load test in Build against the real stack.
