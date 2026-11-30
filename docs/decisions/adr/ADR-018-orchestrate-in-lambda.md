# ADR-018: Run the workflows inside the Lambdas (replaces Step Functions)

**Date**: 2026-11-30
**Status**: Accepted. **Supersedes ADR-005** (Step Functions for chat and sweep).
**Deciders**: Siva Yerasi
**Category**: Compute / Integration
**Reversibility**: 🚪🚪 Two-way (the step functions are unchanged; only who calls them in order changed)

## Context

ADR-005 ran the chat flow and the hourly follow-up job as Step Functions workflows. The owner decided to remove Step Functions to keep the system simpler to understand and explain. ADR-005 had anticipated this: "collapse chat states", and every step was already a plain Python function, with a local runner used by the tests.

## Decision

- **Chat:** API Gateway calls the chat Lambda directly (`POST /api/chat`). `workflow.run_chat` runs the same steps in the same order: validate → route → fetch memory → agent turn (repeat) → [escalate] → guard → audit → reply.
- **Follow-up job:** EventBridge calls a second Lambda (`siva-cos-followups`, 5 min limit) every hour. `workflow.run_sweep` runs list → claim each → group by user → send each → audit.
- **What Step Functions provided, now in code:**
  - *Catch*: any failed step goes to the failure path (`audit_failure` / `audit_sweep_failure`), which logs it and replies honestly. If logging also fails, a fixed reply is still returned.
  - *Retry*: one retry when the memory Lambda is busy, on every chat step.
  - *Turn cap*: the loop stops at `max_turns` (5, lowerable per request) and escalates.
  - *Time limits*: a 22 s request budget. Claude retries stop at the deadline, no new agent turn starts with under 8 s left (the reply says "I ran out of time…"), and the guard skips its Claude check with under 6 s left and takes the conservative path. A Claude call is capped at 12 s, so the whole request fits inside the Lambda's 29 s limit.
- **Permissions tightened:** the chat Lambda keeps Bedrock, the four tables, and the memory Lambda. The follow-up Lambda has only the tasks and audit tables and SES.
- **Response shape:** the page now receives the reply JSON directly. Invalid input is HTTP 400.
- Alarms and the dashboard read API Gateway and Lambda metrics instead of state-machine metrics.

## Options Considered

### Option 1: Keep Step Functions (ADR-005)
- Pros: Retry/Catch visible in the console; stretch +4
- Cons: one more service to explain; per-step Lambda hops; two deploy resources

### Option 2: Run the workflow in the Lambda (chosen)
- Pros: simpler, fewer parts, one process per request; the same code already ran in unit tests
- Cons: stretch +4 given up; no console flowchart; the 29 s limit and time budget are now enforced by our code instead of the service

## Consequences

### Positive
- Fewer AWS resources and one less concept to explain
- Least-privilege improved (the follow-up Lambda cannot call Bedrock or touch chats)
- A chaos token no longer passes through Step Functions logs

### Negative
- The stretch item "Step Functions with Retry/Catch" (+4) is no longer claimed
- A request that would exceed 29 s now ends with an honest "ran out of time" reply, which Step Functions used to enforce at the service level
- The evidence generated under ADR-005 (Gate 2, chaos, reliability) was replaced by runs on the new design

### Follow-up Actions
- [x] Replace `orchestration.py` with `compute.py`; direct API → Lambda route; EventBridge → Lambda
- [x] Move retry/catch/time budget into `workflow.py`; tests for each
- [x] Update page, live tests, scripts, README, workflow doc
- [x] Rerun the live evidence on the deployed stack: Gate 2 (10/10 conflict, 3/3 cap), reliability (3/3), chaos (9/9)

## Review Trigger

If chat replies approach the 29 s limit in practice, or a visual run history is wanted, reintroduce Step Functions for the chat flow (the steps are unchanged functions).

---

## Plain-Language Summary

**What we decided**: The assistant's steps now run one after another inside the Lambda, instead of being driven by AWS's flowchart service.
**What this means for the product**: Nothing changes for users. The same steps run in the same order, with the same safety rules.
**What this costs**: Slightly less cost and less to explain. One stretch item (+4) is no longer claimed.
**What we're giving up**: The flowchart picture in the AWS console.
**What would trigger a change**: Replies getting too close to the 30-second limit.
