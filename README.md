# Memory-Backed Personal Chief of Staff (Infinitra ADV08)

An AI assistant for a busy person. It tracks multi-day tasks, remembers facts across sessions, uses the right memory for each question, prefers the **fresher fact** when facts conflict (and says what changed), and sends **capped** follow-up emails so it never nags.

Spec: [`docs/project-spec.md`](docs/project-spec.md) · Score sheet: [`docs/score-sheet.md`](docs/score-sheet.md) · Owner: Siva Yerasi · Repo: https://github.com/sivayerasi/memory-chief-of-staff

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
7. [Stretch: chaos testing and observability](#7-stretch-chaos-testing-and-observability)
8. [Deploy](#8-deploy)
9. [Demo steps](#9-demo-steps)
10. [Tests and evidence](#10-tests-and-evidence)
11. [Known limits](#11-known-limits)
12. [Repository layout and design records](#12-repository-layout-and-design-records)
13. [API reference](#13-api-reference)
14. [AWS resources](#14-aws-resources)
15. [Troubleshooting](#15-troubleshooting)

---

## 1. Architecture

![Architecture](docs/diagrams/architecture.png)

![Chat flow](docs/diagrams/chat-flow.png)

The same picture in text form:

```mermaid
flowchart LR
  U[Browser] --> CF[CloudFront]
  CF -->|/| S3[(S3 private bucket)]
  CF -->|/api/*| APIGW[API Gateway]
  APIGW --> CH[Chat Lambda]
  CH --> BR[Bedrock Claude]
  CH --> DDB[(DynamoDB: tasks, episodes, audit, sessions)]
  CH --> MEM[Memory Lambda, concurrency 1]
  MEM --> EFS[(EFS: ChromaDB)]
  EB[EventBridge hourly] --> FU[Follow-up Lambda]
  FU --> DDB
  FU --> SES[SES email]
```

Plain-text version with ADR numbers:

```
Browser ─► CloudFront ─┬─ /        → S3 (private bucket, index.html)                        ADR-011
                       └─ /api/*   → API Gateway HTTP API (5 req/s, burst 10)                ADR-015
                                      │ POST /api/chat, GET /api/tasks
                                      ▼
              Chat Lambda (Python 3.12, zip, outside the VPC, 29 s limit)                    ADR-018
   Validate → Route → FetchMemory → AgentTurn ⟲ (until done, max 5 turns) → Guard → Audit → Reply
        (one retry if memory is busy; any failure is logged and answered honestly, never a crash)
                 ├──► Bedrock: Claude Sonnet 4.6 (IAM role, no API key)
                 ├──► DynamoDB: tasks · episodes · audit · sessions                       ADR-006/007/008
                 └──► invoke (retry on throttle)
                         ▼
        ┌──── VPC (isolated subnets, no NAT Gateway, no internet) ────────────┐
        │  Memory Lambda (container image, reserved concurrency = 1)          │      ADR-001
        │      ChromaDB PersistentClient ──► EFS  /mnt/chroma                 │
        └─────────────────────────────────────────────────────────────────────┘

EventBridge (hourly) ─► Follow-up Lambda (5 min limit)                                   ADR-004
   ListDueTasks → ClaimTask (conditional update, each) → GroupByUser → SendDigest (SES, each) → AuditSweep
```

| Service | Used for |
|---|---|
| Lambda | Chat Lambda (all chat and sweep code, `src/app/`), memory Lambda (ChromaDB) |
| Bedrock `converse()` | Claude Sonnet 4.6 via IAM role |
| API Gateway (HTTP API) | Front door, throttled |
| Lambda (in-code workflow) | The chat flow and the follow-up job run as plain steps in `src/app/workflow.py`: one retry, failure logging, turn cap, time budget (ADR-018) |
| DynamoDB | Episodes, open tasks, audit log, short-term session history |
| ChromaDB on EFS | Long-term facts and preferences |
| EventBridge | Hourly proactive follow-up sweep |
| SES | Follow-up digest emails |
| S3 + CloudFront | `index.html`, with `/api/*` routed to the API (same origin, no CORS) |
| IAM | Least-privilege roles; Bedrock access without keys |
| CDK | One-command deploy of everything above |

**Step-by-step workflow** (diagrams, plus inputs, process, outputs, decisions and errors for every step): [`docs/workflow.md`](docs/workflow.md).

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
3. **AgentTurn loop.** Claude answers using only the fetched memory and may call tools. **Lookup tools are limited to the routed memory types, enforced in code** (`src/app/agent.py`): a lookup outside the route is not run, returns "not consulted for this question", and is recorded in the audit log as `blocked`. Writes (save fact, create/complete task, store episode) follow the user's instruction and are not limited. Each turn is one Claude call. The workflow loops until done, the cap (5) is reached, or the time budget runs low.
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

The five spec tools keep their **required** inputs exactly as specified. Optional extras let Claude label in the same call (one fewer Claude request; see [Known limits](#11-known-limits)).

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
| **Max iterations** | The workflow loop (`workflow.py`) repeats `AgentTurn` while `turns < max_turns` (5), and also stops when under 8 s of the 22 s request budget is left ("I ran out of time…"). At the cap → `Escalate`: reply "I'm stuck… what next?", touched tasks marked `blocked`, audited. A request may *lower* its own cap (1–5), never raise it. | Live: turn cap scenario. Unit: 5-turn loop. |
| **Error recovery** | Memory miss → "no record yet". Memory/tool down → `unavailable`, Claude says it couldn't check. Claude throttled → retries with backoff until a 25 s deadline, then a friendly degraded reply. One retry if the memory Lambda is busy, and every failure ends in a logged, honest reply. | Live: memory miss. Unit: unavailable, tool failure, throttling. |
| **Guardrails** | Input validated (`user_id` pattern, message 1–2000 chars). Prompt allows only facts from memory. Grounding guard replaces unsupported claims. No outside names or prices unless asked. Fresher fact only. | Unit: guard blocks "Ravi is in Delhi". |
| **Audit log** | DynamoDB `siva-cos-audit`: per message, memory types + reason, hit/miss per type, each tool with memory type, turns, escalation, guard. Sweep: each claim/skip/email. **Failed requests are logged too** (`chat_failed`, `sweep_failed`). | Live: audit tables in the reliability transcript; chaos test shows failed requests logged. |

---

## 7. Stretch: chaos testing and observability

### Step Functions (+4): not claimed
The workflows originally ran in Step Functions with Retry/Catch on every state (ADR-005). They were moved into the Lambdas to keep the system simpler (ADR-018), so this stretch item is **not claimed**. Its behaviour is kept in code (`src/app/workflow.py`) and unit-tested:
- **Catch:** any failed chat step goes to `audit_failure`, which writes a `chat_failed` audit record and replies "Sorry, I couldn't complete that… I haven't guessed anything." If even that fails, a fixed reply is returned. A failed follow-up step goes to `audit_sweep_failure` (a `sweep_failed` record), and the run still ends cleanly.
- **Retry:** one retry when the memory Lambda is busy, on every chat step. Claude throttling is retried inside the Claude client until the request deadline.
- **Time budget:** 22 s of work inside the 29 s Lambda limit. No new agent turn starts with under 8 s left, and the guard skips its Claude check with under 6 s left.

### Chaos depth (+3)
A request can ask for a fault at a named step. The rules must still hold.
- **Faults** (chat): `route`, `fetch_memory`, `memory_lambda`, `agent_turn`, `guard`, `audit`, and every tool (`tool:save_fact`, …). **Faults** (sweep): `list_due_tasks`, `claim_task`, `group_by_user`, `send_digest`, `audit_sweep`.
- **Security:** the site has no login, so faults are accepted **only with a secret token** (Secrets Manager `siva-cos/chaos-token`). Without it, `faults` is ignored. The Lambda re-reads the secret every 30 s.
- **Token rotation:** the token travels in the request body. It is not written to any log by the app, but `scripts/run_gate2.sh` still **rotates it after every chaos run** (`scripts/rotate_chaos_token.sh`) as a precaution, so a leaked value stops working.
- **Invariants checked live (`tests/integration/test_chaos_live.py`, 9/9 pass):** with Ravi Pune → Mumbai stored, the reply is always Mumbai with the change note, or an honest "couldn't check" / degraded reply. It is never Pune as current, never mixed, never a crash, and always audited. A failed `save_fact` leaves Mumbai current. In the sweep, a failure at any step never produces a duplicate email, and every failure is logged.

### CloudWatch dashboard and alarms (+1)
- Metrics are emitted as CloudWatch **Embedded Metric Format** log lines (namespace `SivaCos/ChiefOfStaff`): `ChatCompleted`, `ChatDegraded`, `ChatLatencyMs`, `ChatTurns`, `MemoryMiss`, `MemoryUnavailable`, `RouteFallback`, `Escalation`, `GuardReplaced`, `FollowupClaimed`, `FollowupSkippedWindow`, `FollowupSkippedTotalCap`, `FollowupEmailSent`, `FollowupEmailFailed`, `SweepFailed`.
- **Dashboard** `siva-cos-chief-of-staff` (link in the `DashboardUrl` stack output): chat volume and degraded replies, latency p50/p95 against the 10 s and 30 s lines, memory misses, guardrails, follow-up cap activity, Lambda health (chat, follow-up, memory), alarm status.
- **3 alarms** email `sivayerasi2@gmail.com` through SNS: chat executions failed/timed out, Lambda errors ≥ 5 in 5 min, degraded replies ≥ 3 in 5 min. AWS sends a one-time subscription confirmation email, so click its link once.

### Load depth (+2): not claimed
A 5-user load test needs a higher Claude quota than the account's 10 requests/minute (see [Known limits](#11-known-limits)). Memory behaviour under concurrency was tested during Explore (`docs/explorations/002-…`): 10 users, 30/30 facts saved, 0 missing, 0 leaked.

---

## 8. Deploy

### Prerequisites
- AWS SSO access to account `705229834629` (profile `infinitra-build`)
- Docker Desktop **running** (builds the memory Lambda image)
- Node.js + AWS CDK CLI v2, Python 3.12+
- SES: the sender/recipient `sivayerasi2@gmail.com` verified (account is in the SES sandbox)
- CDK bootstrapped in the account/region (already done: `CDKToolkit`)

### Easiest: the deploy script

```bash
scripts/deploy.sh            # runs the unit tests first (skip with --skip-tests), checks Docker, AWS login and account, asks for "yes", deploys (retries image-upload timeouts), prints the website link
scripts/deploy.sh --smoke    # same, then runs the smoke tests against the new site
```

### Or step by step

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
- Outputs: `AppUrl` (the demo link), `ApiUrl`, `SweepFunctionName`, `AuditTable`, `DashboardUrl`, `ChaosSecretArn`.
- A warm-up custom resource calls the memory Lambda once per deploy, so no user pays the first ChromaDB start.
- Fresh deploy time: see [Tests and evidence](#10-tests-and-evidence). The 1.7 GB memory image is cached in ECR after the first push.
- Keep the Mac awake during long deploys (`caffeinate -i cdk deploy …`); sleep interrupts the image upload.

**Tear down:** `scripts/destroy.sh` (asks you to type the stack name, then verifies nothing is left), or `cdk destroy SivaCosChiefOfStaff`. Either deletes everything, including all data (~20 min, because VPC Lambda network interfaces release slowly).

---

## 9. Demo steps

Screenshots of the live site (taken by `tests/web/screenshots.mjs`):

| Fresher fact wins | No record yet | Open-tasks panel |
|---|---|---|
| ![Fresher fact wins](docs/screenshots/01-fresher-fact-wins.png) | ![No record yet](docs/screenshots/02-no-record-yet.png) | ![Tasks panel](docs/screenshots/03-tasks-panel.png) |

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

**Audit log** (a masked real sample is in [`docs/evidence/audit-log-sample.json`](docs/evidence/audit-log-sample.json)):
```bash
aws dynamodb query --table-name siva-cos-audit --key-condition-expression "user_id = :u" \
  --expression-attribute-values '{":u":{"S":"demo-siva"}}' \
  --query 'Items[].{msg:message.S,memory:memory_types.L[].S,status:memory_status.M}'
```

**Follow-up and cap:** run the follow-up job for a due task: `aws lambda invoke --function-name siva-cos-followups --cli-binary-format raw-in-base64-out --payload '{"workflow":"sweep","user_ids":["demo-siva"]}' out.json && cat out.json`. Run it again: the second run shows `skipped_window: 1` and sends no email.

---

## 10. Tests and evidence

| Command | What it checks |
|---|---|
| `cd tests/web && npm install && npm test` | 15 page tests (jsdom, no browser): switching user ids, late replies, safe rendering (no `innerHTML`), tags, Enter-to-send, stale task responses, no example suggestions |
| `.venv/bin/pytest` | **110 unit tests**, no AWS: routing, reconciliation (incl. **real ChromaDB** supersede/recall), guard, turn cap, memory miss/unavailable, throttling, sweep cap (incl. 5 racing claims → 1 winner), chaos token gating and rotation |
| `scripts/check_diagrams.py` | Checks the diagram PNGs for overlapping or clipped text (needs Pillow) |
| `scripts/run_gate2.sh` | Live Gate 2: conflict reconciliation (3 scenarios × 3 runs + unrelated fact) and follow-up cap (concurrent sweeps, window, total cap) |
| `GATE2_TESTS=tests/integration/test_reliability.py scripts/run_gate2.sh` | Live Day-4 + cross-session resume transcript |
| `GATE2_TESTS=tests/integration/test_chaos_live.py scripts/run_gate2.sh` | Live chaos: faults at every chat and sweep step (rotates the chaos token afterwards) |

Live tests pace messages ~20 s apart because of the Bedrock quota (see [Known limits](#11-known-limits)). They send a few real emails to the verified demo address.

| Evidence file (`docs/evidence/`) | Content |
|---|---|
| `gate2-conflict-*.json` | 10/10 live passes: fresher fact wins with a note, never mixed, audit shows long-term |
| `gate2-followup-cap-*.json` | 3/3: concurrent sweeps → 1 email; window cap; total cap after 3 |
| `reliability-*.md` / `.json` | Readable transcript: cross-session resume, memory miss, turn-cap escalation, audit tables |
| `chaos-*.json` | 9/9: invariants hold with a fault injected at every chat step and every sweep step |
| `audit-log-sample.json` | 7 real audit records (emails masked), made by `scripts/export_audit_sample.py` |
| `step2-live-check.json` | First end-to-end check (Pune → Mumbai, no record yet, task creation) |

**Not yet done:** a timed fresh deploy (`cdk destroy`, then `cdk deploy` from an empty account) and the 5-user load test (needs a higher Claude quota). `cdk deploy` has been run from scratch once (first deploy, ~17 min with a cold image upload) and as in-place updates many times.

---

## 11. Known limits

- **Bedrock quota:** Claude Sonnet 4.6 is limited to **10 requests/minute for the whole account** (shared; quota `L-00FF3314`, adjustable). A message uses 2–4 requests, so roughly 3 messages/minute. Mitigations: labels inline in tool calls, deadline-aware retries, graceful degraded replies. A 5-user load test needs a quota increase.
- **SES sandbox:** follow-ups go to the verified demo address only.
- **Unauthenticated demo** (spec): anyone who knows a user id can see that user's tasks. Test data only; the page says so. The API is throttled (5 req/s).
- **ChromaDB single writer:** heavy bursts queue (~0.5–1 s per memory call). Switch to a Chroma server on EC2 if p95 > 10 s (ADR-001 review trigger).
- **Cold start:** about 3.7 s extra on the first memory call after idle. A warm-up runs on every deploy.
- **Chaos token:** fault injection needs a secret token sent in the request. It is rotated after every chaos run, and the Lambda re-reads it every 30 s.
- **Alarm email:** AWS sends a one-time confirmation to the alarm address; alarms stay silent until it is clicked.

---

## 12. Repository layout and design records

| Path | What |
|---|---|
| `infra/` | CDK app: `data.py`, `memory.py`, `compute.py`, `api.py`, `web.py`, `observability.py` |
| `src/app/` | Chat and follow-up Lambda code, 13 flat files, no sub-folders (table below) |
| `src/memory/` | Memory Lambda container (ChromaDB 1.5.9 on EFS) |
| `web/index.html` | UI (single file): per-user chat view, tagged replies, open-tasks panel, demo notice |
| `tests/unit/`, `tests/integration/` | Unit tests (moto, fake Claude, real ChromaDB); live tests |
| `tests/web/` | jsdom page tests, and `screenshots.mjs` (headless Chrome via puppeteer-core) |
| `scripts/` | `deploy.sh`, `destroy.sh` (safe deploy / teardown, shared helpers in `_common.sh`), `run_gate2.sh` (live tests + evidence), `rotate_chaos_token.sh`, `make_diagrams.py` + `check_diagrams.py` (diagrams), `export_audit_sample.py` (audit sample) |
| `docs/project-spec.md`, `docs/score-sheet.md` | The assignment and its score sheet |
| `docs/diagrams/`, `docs/screenshots/` | Architecture and chat-flow diagrams (SVG + PNG); live-site screenshots |
| `docs/explorations/` | Explore spikes (ChromaDB on EFS; concurrency) |
| `docs/workflow.md` | Chat and follow-up workflows, step by step (inputs, process, outputs, decisions, errors) |
| `docs/decisions/` | Brief, compliance, NFRs, risks, backlog, agent spec, ADRs |
| `docs/explorations/scripts/` | The 3 Explore test scripts that produced the ChromaDB numbers. The rest of the experiment (CDK stack, Lambda) was removed from the tree and is in git history: `git show 3242c2e:spike/efs-chroma/stack.py` |

**Reading `src/app/`** (start with `handler.py`, then `workflow.py`):

| File | What is inside |
|---|---|
| `handler.py` | Entry point AWS calls: the two web routes and the hourly sweep event |
| `workflow.py` | The chat flow and the follow-up job, in order, with retry and failure handling |
| `agent.py` | The Claude part: route, fetch memory, one agent turn |
| `guardrails.py` | Input check, grounding guard, turn-cap escalation |
| `audit.py` | Audit record per message, including failed ones |
| `followups.py` | The hourly sweep and the frequency cap |
| `tools.py` | The 7 tools Claude can call |
| `store.py` | Reading and writing facts, episodes, tasks and short-term sessions |
| `reconcile.py` | "Fresher fact wins" logic (pure code, no AWS) |
| `clients.py` | Bedrock (Claude), the memory Lambda client, and the dependency container |
| `faults.py` | Chaos switches (need the secret token) |
| `config.py`, `common.py` | Settings from environment variables; errors, small helpers, CloudWatch metrics |
| `prompts/` | The prompt text files |

| ADR | Decision |
|---|---|
| 001 | ChromaDB on EFS behind a single-copy memory Lambda |
| 002 | Hybrid memory routing (Claude decides, code enforces and logs) |
| 003 | Fresher fact: labels on save, code picks newest, drift safety net |
| 004 | Follow-up cap via claim-first conditional update |
| 005 | ~~Step Functions for chat and sweep~~ (superseded by 018) |
| 006–016 | Episodes, tables, sessions, escalation, embeddings, tests, observability (013), chaos (014), cost guards, tooling |
| 011 | Private S3 + CloudFront, API under `/api` |
| 017 | Extra tools `create_task` / `complete_task` |
| 018 | Run the workflows inside the Lambdas (replaces Step Functions) |

---

## 13. API reference

Base URL is `AppUrl` (CloudFront). All calls go through `/api/*`.

**`POST /api/chat`**

| Field | Required | Notes |
|---|---|---|
| `user_id` | yes | letters, digits, `-`, `_` |
| `message` | yes | 1 to 2000 characters |
| `max_turns` | no | 1 to 5; can lower the cap, never raise it |
| `faults`, `chaos_token` | no | test only; ignored without the secret token |

200 reply:

```json
{
  "request_id": "...",
  "reply": "Ravi's office is currently in Mumbai (updated from Pune).",
  "memory_used": ["long_term"],
  "memory_status": {"long_term": "hit"},
  "route_reason": "...",
  "tools_called": ["recall_facts"],
  "turns": 2,
  "escalated": false
}
```

`degraded: true` is added when the reply is the honest fallback. Invalid input returns HTTP 400 with `{"invalid": true, ...}`.

**`GET /api/tasks?user_id=<id>`** returns the user's tasks (open, blocked, done) for the side panel.

---

## 14. AWS resources

| Resource | Name | Notes |
|---|---|---|
| Lambda (chat + tasks API) | `siva-cos-steps` | Python 3.12, arm64, 512 MB, 29 s |
| Lambda (follow-ups) | `siva-cos-followups` | 512 MB, 300 s |
| Lambda (memory) | `siva-cos-memory` | container, arm64, 2048 MB, 60 s, in VPC, reserved concurrency 1 |
| DynamoDB | `siva-cos-tasks` (GSI `by_status_due`), `siva-cos-episodes`, `siva-cos-audit`, `siva-cos-sessions` | on-demand; sessions use TTL `expires_at` |
| EFS | `siva-cos-chroma` | ChromaDB files |
| VPC | `siva-cos-vpc` | 2 isolated subnets, no NAT |
| API Gateway | `siva-cos-api` | 5 requests/s, burst 10 |
| CloudFront + S3 | private bucket | serves `index.html` and routes `/api/*` |
| EventBridge rule | `siva-cos-followup-sweep` | every hour, input `{"workflow":"sweep"}` |
| Secrets Manager | `siva-cos/chaos-token` | chaos test token |
| SNS + alarms | `siva-cos-alarms`, 3 CloudWatch alarms | email to the demo address |
| CloudWatch dashboard | `siva-cos-chief-of-staff` | |
| SES identity | `sivayerasi2@gmail.com` | created outside the stack |
| Log groups | one per Lambda | 7-day retention |

---

## 15. Troubleshooting

| Symptom | Fix |
|---|---|
| "token expired" or no credentials | `aws sso login --profile infinitra-build` |
| CDK uses wrong credentials | The scripts export the SSO session, which avoids a stale `~/.aws/credentials` entry. Do the same by hand (see Deploy). |
| "Cannot connect to the Docker daemon" | Open Docker Desktop and wait until it is running. |
| Image upload timed out | `deploy.sh` retries 3 times. Keep the Mac awake. |
| Node version warning from CDK | Harmless. Silence with `JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1`. |
| First deploy is slow | The 1.7 GB memory image uploads once; later deploys reuse it. |
| No alarm emails after a new deploy | Click the SNS confirmation link in the email again. |
| Reply says "Sorry, I couldn't complete that" | Usually the Bedrock quota (10 requests/minute). Wait a minute and retry. |
| Follow-up email missing | Check Spam. SES is in sandbox mode. |
| Page looks old after a deploy | Hard refresh with Cmd+Shift+R. |
