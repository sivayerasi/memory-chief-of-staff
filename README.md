# Memory-Backed Personal Chief of Staff (Infinitra ADV08)

An assistant that resumes multi-day tasks, consults the right memory for each question (short-term, long-term, episodic), prefers the fresher fact when facts conflict, and sends capped follow-up emails.

> Status: **walking skeleton** (build step 1). Memory lookups, tools, reconciliation and the follow-up sweep are stubs. See `docs/decisions/build-readiness.md` for the build order.

## Architecture

```
Browser ─► CloudFront ─┬─ /       → S3 (private, index.html)               ADR-011
                       └─ /api/*  → API Gateway HTTP API (5 rps, burst 10) ADR-015
                                      │ POST /api/chat → StartSyncExecution
                                      ▼
                          Step Functions Express (chat)                     ADR-005
     Validate → Route → FetchMemory → AgentTurn ⟲ (≤5) → Guard → Audit → Reply
                                      ▼
                   Steps Lambda (zip, no VPC) ──► Bedrock Claude Sonnet 4.6 (IAM role, no API key)
                         │              └────► DynamoDB: tasks, episodes, audit, sessions   ADR-006/007/008
                         ▼ invoke (retry on throttle)
         ┌── VPC (isolated, no NAT) ─────────────────────────┐
         │ Memory Lambda (container, reserved concurrency 1)  │  ADR-001
         │     ChromaDB ──► EFS /mnt/chroma                    │
         └────────────────────────────────────────────────────┘

EventBridge (hourly) ─► Step Functions (sweep): ListDueTasks → Claim → Group → SendDigest (SES) → Audit   ADR-004
```

Design records: `docs/decisions/adr/`. Explore findings: `docs/explorations/explore.md`.

## Layout

| Path | What | ADRs |
|---|---|---|
| `infra/` | CDK app (Python), one stack `SivaCosChiefOfStaff` | 001, 005, 007, 011, 015 |
| `src/steps/` | Steps Lambda: one function, each Step Functions state calls an `action` | 002–005, 009, 014 |
| `src/memory/` | Memory Lambda container: ChromaDB on EFS | 001, 003, 010 |
| `web/index.html` | Thin UI: user id, message, open-tasks panel | 011 |
| `tests/unit/` | Fast local tests (moto + fake Claude) | 012 |
| `tests/integration/` | Tests against a deployed stack (`CHIEF_URL`) | 012 |
| `spike/` | Explore code, kept for reference only | — |

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

## Run tests

```bash
.venv/bin/pytest                      # unit tests, no AWS needed
CHIEF_URL=https://<cloudfront-domain> .venv/bin/pytest tests/integration -q
```

## Deploy

Requires Docker Desktop running and an SSO login for account `705229834629`.

```bash
aws sso login --profile infinitra-build
eval "$(aws configure export-credentials --profile infinitra-build --format env)"
cd infra
cdk deploy SivaCosChiefOfStaff
```

The app is pinned to account `705229834629` / `us-east-1` in `infra/app.py`. First deploy takes ~25–35 min (1.7 GB memory image, CloudFront). The `AppUrl` output is the demo link.

Tear down: `cdk destroy SivaCosChiefOfStaff` (all data is deleted).
