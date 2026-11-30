# ADR-005: Step Functions orchestration for chat and follow-up sweep

**Date**: 2026-11-29
**Status**: Superseded by ADR-018 (Step Functions was removed on 2026-11-30; this record is kept for history)
**Deciders**: Siva Yerasi
**Category**: Compute / Integration
**Reversibility**: 🚪 One-way-ish (shapes code structure; mitigated by plain-function steps)

## Context

Scope includes all stretch items. Step Functions with `Retry`/`Catch` is +4 and gives natural fault-injection points for chaos depth (+3). Constraints: < 30 s reply, p95 < 10 s, ≤ $25/month.

## Decision

- **Chat**: API Gateway HTTP API → Step Functions **Express, synchronous** (`StartSyncExecution` service integration) → reply JSON to the page.
  States: `Validate → Route → FetchMemory → AgentTurn ⟲ (Choice: done? turns < 5) → Guard → Audit → Reply`, with `Escalate` when turns reach 5.
- **Sweep**: EventBridge schedule → Step Functions workflow: `ListDueTasks → Map(ClaimTask) → GroupByUser → Map(SendDigest) → Audit`.
- Every Task state: `Retry` (2 attempts, backoff, on Lambda/service errors), `Catch` → degraded path (e.g. "couldn't check memory right now", audited).
- **One "steps" Lambda** (zip, outside VPC) handles all chat/sweep actions via an `action` field, so one cold start. It invokes the memory Lambda (ADR-001) with retry on throttling.
- **Steps are plain Python functions**, runnable by a local in-process runner for unit tests and as a fallback.
- Per-step timeouts sized so the whole sync execution stays < 29 s.

## Options Considered

### Option 1: No Step Functions (Lambda loop)
- Pros: simplest, fastest
- Cons: forfeits +4; weaker chaos story

### Option 2: Step Functions for chat + sweep (chosen)
- Pros: +4; clear Retry/Catch and turn cap in the state graph; chaos injection per state
- Cons: ~1 extra day; per-transition latency

### Option 3: Step Functions for sweep only
- Pros: less work; chat stays fast
- Cons: +4 may not be awarded if the main flow isn't orchestrated

Score: Option 1 3.6, **Option 2 4.1**, Option 3 4.0.

## Consequences

### Positive
- Turn cap, retries and fallbacks visible in the console graph (good grading evidence)
- Express pricing ≈ $1 per million executions

### Negative
- Added latency per state; must watch p95
- More CDK (state machine definitions, IAM for `states:StartSyncExecution`)

### Follow-up Actions
- [ ] State machine definitions in CDK with Retry/Catch on every Task (Siva)
- [ ] Local runner for steps (unit tests) (Siva)
- [ ] Latency check: p95 < 10 s through the state machine (Siva)

## Review Trigger

p95 > 10 s or any > 30 s reply attributable to orchestration overhead → collapse chat states into fewer Lambda calls (keep sweep on Step Functions).

---

## Plain-Language Summary

**What we decided**: The assistant's steps run as an AWS-managed flowchart that automatically retries failures and falls back gracefully.
**What this means for the product**: More reliable answers; the grader can see the steps, retries, and the 5-turn limit.
**What this costs**: About $0; around 1 extra day of work.
**What we're giving up**: A little speed per message.
**What would trigger a change**: If replies get too slow, merge some steps.
