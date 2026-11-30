# Build Readiness: Memory-Backed Personal Chief of Staff (ADV08)

> **Update 2026-11-30:** Step Functions was removed (ADR-018). The chat flow and the hourly follow-up job now run as plain steps inside two Lambdas (`siva-cos-steps` for chat, `siva-cos-followups` for the sweep). Everything else below is unchanged. See `README.md` and `docs/workflow.md` for the current diagram.

**Date**: 2026-11-29 | **Owner**: Siva Yerasi
**Decisions completed**: 16 (ADR-001 … ADR-016)
**Decisions deferred**: none

## Architecture at a Glance

```
Browser ─► CloudFront ─┬─ /       → S3 (private, index.html)
                       └─ /api/*  → API Gateway HTTP API (5 rps, burst 10)
                                      │ StartSyncExecution
                                      ▼
                          Step Functions Express (chat)
     Validate → Route → FetchMemory → AgentTurn ⟲ (≤5) → Guard → Audit → Reply
                                      │ (Retry/Catch on every state)
                                      ▼
                   Steps Lambda (zip, no VPC) ──► Bedrock Claude Sonnet 4.6 (IAM)
                         │              └────► DynamoDB: tasks, episodes, audit, sessions
                         │ invoke (retry on throttle)
                         ▼
         ┌── VPC (isolated, no NAT) ─────────────────────────┐
         │ Memory Lambda (container, arm64, reserved conc 1) │
         │     ChromaDB PersistentClient ──► EFS /mnt/chroma │
         └───────────────────────────────────────────────────┘

EventBridge (hourly) ─► Step Functions (sweep)
     ListDueTasks → Map(ClaimTask: conditional update) → GroupByUser → Map(SendDigest → SES) → Audit

CloudWatch: EMF metrics, 1 dashboard, 3 alarms → SNS email
```

- **Compute**: Lambda (steps Lambda zip; memory Lambda container), Step Functions (Express sync for chat, workflow for sweep)
- **Data**: ChromaDB on EFS (facts, ADR-001/003); DynamoDB on-demand × 4 (ADR-006/007/008)
- **API**: CloudFront `/api/*` → HTTP API → `StartSyncExecution` (ADR-005/011)
- **Deployment**: one `cdk deploy` (CDK Python), account 705229834629, `us-east-1`
- **Agent orchestration**: hybrid routing (forced `route_query`), ≤ 5 turns then escalate (ADR-002/009)

## Build Constraints (from decisions)

- Memory Lambda reserved concurrency **1**; steps Lambda retries `TooManyRequestsException` with backoff + jitter
- Chroma client reset on any error; collection bootstrapped before traffic
- Facts: `label_fact` on save → supersede same `user_id+subject+attribute`; recall ≤ 5, newest `saved_at` wins with `changed_from` note
- Follow-ups: claim-first conditional `UpdateItem`; one digest per user per sweep; `FOLLOWUP_WINDOW_SECONDS` (86400; demo 120), `FOLLOWUP_MAX_TOTAL` (3)
- Bedrock IAM: inference profile ARN + foundation-model ARNs in us-east-1, us-east-2, us-west-2
- SES: sandbox; send only to the verified `sivayerasi2@gmail.com`
- Whole sync execution < 29 s; p95 target < 10 s
- All resources prefixed `siva-cos`, tagged `project=siva-cos`, `RemovalPolicy.DESTROY`
- No API keys, no NAT Gateway

## Known Risks Entering Build

- **R3** LLM reliability: invariants live in code; prove with automated tests early
- Step Functions latency (ADR-005 review trigger)
- Slow image deploy (~25 min first time); CloudFront adds 5–10 min
- SSO session expiry during long deploys (re-login first)
- `status` is a DynamoDB reserved word, so use `ExpressionAttributeNames`

## Recommended Build Order

1. **Walking skeleton**: CDK app with DynamoDB tables, memory Lambda (from spike) + EFS, steps Lambda, chat state machine (Validate → Route → Reply), HTTP API, S3 + CloudFront `index.html`. One message round-trips end to end.
2. **Memory + routing**: 5 tools, `route_query`, `label_fact`, supersede logic, audit records, no-invention guard, turn cap + escalation.
3. **Gate 2 tests**: automated conflict reconciliation + follow-up cap tests (local and deployed).
4. **Follow-up sweep**: EventBridge → sweep state machine → claim → SES digest.
5. **Reliability evidence**: memory-miss, turn-cap, audit demos; cross-session resume transcript.
6. **README + diagram**; fresh `cdk deploy` rehearsal (baseline complete).
7. **Stretch**: chaos flags + harness, 5–10 user load test, CloudWatch metrics/dashboard/alarms, budget alert.
