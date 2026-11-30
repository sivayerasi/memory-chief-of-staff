# Memory-Backed Personal Chief of Staff (Infinitra ADV08)

An AI assistant for a busy person. It tracks multi-day tasks, remembers facts across sessions, uses the right memory for each question, prefers the **fresher fact** when facts conflict (and says what changed), and sends **capped** follow-up emails so it never nags.

- **Model:** `us.anthropic.claude-sonnet-4-6` via Amazon Bedrock `converse()`, authenticated by the Lambda's **IAM role** (no API key)
- **Region / account:** `us-east-1` / `705229834629`
- **Deploy:** one command, `cdk deploy` (CDK in Python)

---

## Contents

1. [Architecture](#1-architecture)
2. [Memory-routing design](#2-memory-routing-design)
3. [Fresher fact wins (reconciliation)](#3-fresher-fact-wins-reconciliation)
4. [Follow-ups and the frequency cap](#4-follow-ups-and-the-frequency-cap)
5. [Tools](#5-tools)
6. [Reliability and guardrails (Day 4)](#6-reliability-and-guardrails-day-4)
7. [Deploy](#7-deploy)
8. [Demo steps](#8-demo-steps)
9. [Tests and evidence](#9-tests-and-evidence)
10. [Known limits](#10-known-limits)
11. [Repository layout and design records](#11-repository-layout-and-design-records)

---

## 1. Architecture

```
Browser ─► CloudFront ─┬─ /        → S3 (private bucket, index.html)                        ADR-011
                       └─ /api/*   → API Gateway HTTP API (5 req/s, burst 10)                ADR-015
                                      │ POST /api/chat → Step Functions StartSyncExecution
                                      │ GET  /api/tasks → steps Lambda
                                      ▼
                    Step Functions Express (chat, synchronous)                             ADR-005
   Validate → Route → FetchMemory → AgentTurn ⟲ (until done, max 5 turns) → Guard → Audit → Reply
                         (Retry/Catch on every state → friendly degraded reply, never a crash)
                                      │
                                      ▼
              Steps Lambda (Python 3.12, zip, outside the VPC)
                 ├──► Bedrock: Claude Sonnet 4.6 (IAM role)
                 ├──► DynamoDB: tasks · episodes · audit · sessions                       ADR-006/007/008
                 └──► invoke (retry on throttle)
                         ▼
        ┌──── VPC (isolated subnets, no NAT Gateway, no internet) ────────────┐
        │  Memory Lambda (container image, reserved concurrency = 1)          │      ADR-001
        │      ChromaDB PersistentClient ──► EFS  /mnt/chroma                 │
        └─────────────────────────────────────────────────────────────────────┘

EventBridge (hourly) ─► Step Functions Standard (sweep)                                  ADR-004
   ListDueTasks → Map(ClaimTask: conditional update) → GroupByUser → Map(SendDigest → SES) → AuditSweep
```

| Service | Used for |
|---|---|
| Lambda | Steps Lambda (all chat and sweep steps), memory Lambda (ChromaDB) |
| Bedrock `converse()` | Claude Sonnet 4.6 via IAM role |
| API Gateway (HTTP API) | Front door, throttled |
| Step Functions | Chat orchestration (Express, sync) and follow-up sweep (Standard), Retry/Catch |
| DynamoDB | Episodes, open tasks, audit log, short-term session history |
| ChromaDB on EFS | Long-term facts and preferences |
| EventBridge | Hourly proactive follow-up sweep |
| SES | Follow-up digest emails |
| S3 + CloudFront | `index.html`, with `/api/*` routed to the API (same origin, no CORS) |
| IAM | Least-privilege roles; Bedrock access without keys |
| CDK | One-command deploy of everything above |

**Why ChromaDB runs this way.** Lambda's disk is wiped when a worker stops, so ChromaDB's files live on EFS. Explore showed that many Lambda copies writing to the same ChromaDB on EFS deadlock (0/15 facts saved), while one copy at a time saved 30/30 with 10 users. So the memory Lambda has reserved concurrency 1, and callers retry with backoff. The memory Lambda sits in an isolated VPC (EFS needs a VPC). The main Lambda stays outside it, so no NAT Gateway (~$33/month) is needed. See `docs/explorations/explore.md`.

---

## 2. Memory-routing design

| Memory | Holds | Store | Example question |
|---|---|---|---|
| **short_term** | The current conversation and the last 10 messages (7-day TTL), so a new session can continue | DynamoDB `sessions` | "Continue where we left off" |
| **long_term** | Durable facts and preferences, timestamped | ChromaDB on EFS | "Where is Ravi based?" |
| **episodic** | Past actions, their outcome, and success | DynamoDB `episodes` | "Did emailing Ravi on Friday work last time?" |
| **tasks** | Open / blocked / done tasks | DynamoDB `tasks` | "What's still pending?" |

**How a message is routed (ADR-002, hybrid):**

1. **Route.** Claude is forced to call `route_query` and returns `{"memory": [...], "reason": "..."}`. Code validates it (unknown types dropped). If Claude is unavailable, it falls back to consulting all memory.
2. **FetchMemory.** Code fetches exactly those memory types. No Claude call here. Each result is `hit`, `miss` (prompt says "no record yet"), or `unavailable` (prompt says "couldn't check it").
3. **AgentTurn loop.** Claude answers using only the fetched memory and may call tools. Each turn is one Claude call. The state machine loops until done or the cap (5) is reached.
4. **Guard.** If every needed memory missed and nothing was saved, a grounding check runs. Unsupported claims are replaced with an honest "No record yet…".
5. **Audit.** One record per message: memory types and reason, hit/miss per type, every tool call with its memory type, turns, escalation, and guard result.

**How plans span sessions:** tasks live in DynamoDB, outcomes in episodes, facts in ChromaDB, and recent conversation in `sessions`. A new request on another day starts with no in-process state, re-fetches what it needs, and continues (see the cross-session transcript in `docs/evidence/`).

---

## 3. Fresher fact wins (reconciliation)

ADR-003. The winner is chosen by **code from timestamps**, not by Claude's judgement. Claude only writes the sentence.

- **On save:** `save_fact` carries labels `subject / attribute / value` (e.g. `ravi / location / Mumbai`). Claude supplies them inline and reuses existing labels, which are shown in the prompt. The memory Lambda marks every **active** fact with the same user + subject + attribute as `superseded` (with `superseded_by`), stores the new one as `active` with `saved_at`, and records `previous_value`. Facts are never deleted.
- **On recall** (at most 5 facts): if a stale fact matches, its replacement is always fetched too. Code groups facts by `(subject, attribute)`. The newest `saved_at` is **CURRENT**, and older ones become **CHANGED FROM** notes. Claude is told to answer with CURRENT and mention the change, never mixing them.
- **Safety net for label drift:** if the same subject has two current facts whose attributes mean the same thing (e.g. `office_city` vs `location`), the newer one is marked as possibly replacing the older one, and both are ordered newest first.

Live result: *"Ravi's office is currently in **Mumbai** (updated from Pune)."*, 9/9 runs plus the unrelated-fact check.

---

## 4. Follow-ups and the frequency cap

ADR-004. **Claim first, then send.**

- Hourly, EventBridge starts the sweep: find open/blocked tasks due now or earlier.
- Each task is claimed with **one conditional DynamoDB update**. It succeeds only if no follow-up was sent in the last `FOLLOWUP_WINDOW_SECONDS` (24 h) **and** fewer than `FOLLOWUP_MAX_TOTAL` (3) were sent in total. Two overlapping sweeps cannot both win, so a task never gets a duplicate.
- Claimed tasks are grouped into **one digest email per user** (SES).
- Every claim, skip (`window` / `total_cap`), and email is audited. A failed send is not retried inside the window (errs toward not nagging).

Live result: two sweeps at the same moment → exactly 1 email. Another sweep inside 24 h → 0. After 3 → never again.

---

## 5. Tools

The five spec tools keep their **required** inputs exactly as specified. Optional extras let Claude label in the same call (one fewer Claude request; see [Known limits](#10-known-limits)).

| Tool | Required input | Optional | Store |
|---|---|---|---|
| `recall_facts` | `query: string` | | ChromaDB |
| `save_fact` | `text: string` | `subject`, `attribute`, `value` | ChromaDB (timestamped, supersedes) |
| `recall_episodes` | `action: string` | `action_key` | DynamoDB |
| `store_episode` | `action: string`, `outcome: string`, `success: bool` | `action_key` | DynamoDB |
| `list_open_tasks` | `user_id: string` | | DynamoDB |
| `create_task` *(addition)* | `title: string` | `due_at` | DynamoDB |
| `complete_task` *(addition)* | `task_id: string` | | DynamoDB |

**Why two extra tools (ADR-017):** the spec's tools can list tasks but not create or close them, so "resume a multi-day task" and "follow-up" would have nothing to act on. `user_id` for every tool comes from the validated request, never from the model.

---

## 6. Reliability and guardrails (Day 4)

| Pattern | How | Evidence |
|---|---|---|
| **Max iterations** | Step Functions `Choice` loops `AgentTurn` while `turns < max_turns` (5). At the cap → `Escalate`: reply "I'm stuck… what next?", touched tasks marked `blocked`, audited. A request may *lower* its own cap (1–5), never raise it. | Live: turn cap scenario. Unit: 5-turn loop. |
| **Error recovery** | Memory miss → "no record yet". Memory/tool down → `unavailable`, Claude says it couldn't check. Claude throttled → retries with backoff until a 25 s deadline, then a friendly degraded reply. Retry/Catch on every state. | Live: memory miss. Unit: unavailable, tool failure, throttling. |
| **Guardrails** | Input validated (`user_id` pattern, message 1–2000 chars). Prompt allows only facts from memory. Grounding guard replaces unsupported claims. No outside names or prices unless asked. Fresher fact only. | Unit: guard blocks "Ravi is in Delhi". |
| **Audit log** | DynamoDB `siva-cos-audit`: per message, memory types + reason, hit/miss per type, each tool with memory type, turns, escalation, guard. Sweep: each claim/skip/email. | Live: audit tables in the reliability transcript. |

---

## 7. Deploy

### Prerequisites
- AWS SSO access to account `705229834629` (profile `infinitra-build`)
- Docker Desktop **running** (builds the memory Lambda image)
- Node.js + AWS CDK CLI v2, Python 3.12+
- SES: the sender/recipient `sivayerasi2@gmail.com` verified (account is in the SES sandbox)
- CDK bootstrapped in the account/region (already done: `CDKToolkit`)

### Steps

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

aws sso login --profile infinitra-build
# CDK may read a stale [infinitra-build] entry in ~/.aws/credentials; exporting the SSO session avoids it:
eval "$(aws configure export-credentials --profile infinitra-build --format env)"
export AWS_REGION=us-east-1

cd infra
cdk deploy SivaCosChiefOfStaff
```

- `infra/app.py` pins the account and region, so CDK refuses to deploy anywhere else.
- Outputs: `AppUrl` (the demo link), `ApiUrl`, `ChatStateMachineArn`, `SweepStateMachineArn`, `AuditTable`.
- A warm-up custom resource calls the memory Lambda once per deploy, so no user pays the first ChromaDB start.
- Fresh deploy time: see [Tests and evidence](#9-tests-and-evidence). The 1.7 GB memory image is cached in ECR after the first push.
- Keep the Mac awake during long deploys (`caffeinate -i cdk deploy …`); sleep interrupts the image upload.

**Tear down:** `cdk destroy SivaCosChiefOfStaff` deletes everything, including all data (~20 min, because VPC Lambda network interfaces release slowly).

---

## 8. Demo steps

Open `AppUrl`, enter a user id (e.g. `demo-siva`), and send these one at a time. The line under each reply shows the memory used, hit/miss, and tools.

| # | Message | Shows |
|---|---|---|
| 1 | `Ravi's office is in Pune.` | `save_fact` → long-term |
| 2 | `Update: Ravi moved to Mumbai.` | Supersede: "(updated from Pune)" |
| 3 | `Where is Ravi based?` | **Fresher fact wins, with a note** |
| 4 | `What's Ravi's phone number?` | **Memory miss → "no record yet"** |
| 5 | `I'm planning a Delhi trip Dec 10-12. Track: book the flight, book a hotel, confirm the meeting with Ravi.` | 3 tasks in the panel |
| 6 | `I booked the flight, it went smoothly. Mark it done.` | `complete_task` + `store_episode` |
| 7 | *(new browser tab / later)* `What's still pending for my Delhi trip?` | **Cross-session resume** |
| 8 | `Did booking the flight go well last time?` | Episodic memory |

**Turn cap:** `curl -X POST $AppUrl/api/chat -H 'content-type: application/json' -d '{"user_id":"demo-siva","message":"Track: renew passport by Dec 20","max_turns":1}'` → escalates and blocks the task.

**Audit log:**
```bash
aws dynamodb query --table-name siva-cos-audit --key-condition-expression "user_id = :u" \
  --expression-attribute-values '{":u":{"S":"demo-siva"}}' \
  --query 'Items[].{msg:message.S,memory:memory_types.L[].S,status:memory_status.M}'
```

**Follow-up and cap:** start the sweep (Step Functions console → `siva-cos-sweep` → Start execution, input `{"user_ids":["demo-siva"]}`) for a due task. Start it again: the second run shows `skipped_window: 1` and sends no email.

---

## 9. Tests and evidence

| Command | What it checks |
|---|---|
| `.venv/bin/pytest` | 66 unit tests, no AWS: routing, reconciliation (incl. **real ChromaDB** supersede/recall), guard, turn cap, memory miss/unavailable, throttling, sweep cap (incl. 5 racing claims → 1 winner) |
| `scripts/run_gate2.sh` | Live Gate 2: conflict reconciliation (3 scenarios × 3 runs + unrelated fact) and follow-up cap (concurrent sweeps, window, total cap) |
| `GATE2_TESTS=tests/integration/test_reliability.py scripts/run_gate2.sh` | Live Day-4 + cross-session resume transcript |

Live tests pace messages ~20 s apart because of the Bedrock quota (see below).

| Evidence file (`docs/evidence/`) | Content |
|---|---|
| `gate2-conflict-*.json` | 10/10 live passes: fresher fact wins with a note, never mixed, audit shows long-term |
| `gate2-followup-cap-*.json` | 3/3: concurrent sweeps → 1 email; window cap; total cap after 3 |
| `reliability-*.md` / `.json` | Readable transcript: cross-session resume, memory miss, turn-cap escalation, audit tables |
| `step2-live-check.json` | First end-to-end check (Pune → Mumbai, no record yet, task creation) |
| `fresh-deploy-*.md` | Timed `cdk destroy` + `cdk deploy` from scratch, then tests |

---

## 10. Known limits

- **Bedrock quota:** Claude Sonnet 4.6 is limited to **10 requests/minute for the whole account** (shared; quota `L-00FF3314`, adjustable). A message uses 2–4 requests, so roughly 3 messages/minute. Mitigations: labels inline in tool calls, deadline-aware retries, graceful degraded replies. A 5-user load test needs a quota increase.
- **SES sandbox:** follow-ups go to the verified demo address only.
- **Unauthenticated demo** (spec): anyone who knows a user id can see that user's tasks. Test data only; the page says so.
- **ChromaDB single writer:** heavy bursts queue (~0.5–1 s per memory call). Switch to a Chroma server on EC2 if p95 > 10 s (ADR-001 review trigger).
- **Cold start:** about 3.7 s extra on the first memory call after idle.

---

## 11. Repository layout and design records

| Path | What |
|---|---|
| `infra/` | CDK app: `data.py`, `memory.py`, `orchestration.py`, `api.py`, `web.py` |
| `src/steps/` | Steps Lambda: `actions/` (one per state), `tools/`, `clients/`, `prompts/`, `reconcile.py`, `runner.py` (local state-machine runner) |
| `src/memory/` | Memory Lambda container (ChromaDB 1.5.9 on EFS) |
| `web/index.html` | UI: user id, message, open-tasks panel, demo notice |
| `tests/unit/`, `tests/integration/` | Unit tests (moto, fake Claude, real ChromaDB); live tests |
| `scripts/run_gate2.sh` | Runs live tests against the deployed stack and saves evidence |
| `docs/explorations/` | Explore spikes (ChromaDB on EFS; concurrency) |
| `docs/decisions/` | Brief, compliance, NFRs, risks, backlog, agent spec, ADRs |
| `spike/` | Explore code (reference only) |

| ADR | Decision |
|---|---|
| 001 | ChromaDB on EFS behind a single-copy memory Lambda |
| 002 | Hybrid memory routing (Claude decides, code enforces and logs) |
| 003 | Fresher fact: labels on save, code picks newest, drift safety net |
| 004 | Follow-up cap via claim-first conditional update |
| 005 | Step Functions for chat and sweep |
| 006–016 | Episodes, tables, sessions, escalation, embeddings, tests, observability, chaos, cost guards, tooling |
| 011 | Private S3 + CloudFront, API under `/api` |
| 017 | Extra tools `create_task` / `complete_task` |
