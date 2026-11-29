# ADR-004: Follow-up cap via claim-first DynamoDB conditional update

**Date**: 2026-11-29
**Status**: Accepted
**Deciders**: Siva Yerasi
**Category**: Data / Integration
**Reversibility**: 🚪🚪 Two-way

## Context

Gate 2 and R1/R3/R4 require proactive follow-ups (EventBridge sweep → SES) to respect a frequency cap: ≤ 1 email per task per 24 h, ≤ 3 total per task (NFR-6). Overlapping sweeps or Lambda retries must not double-send.

## Decision

**Claim first, then send.** For each eligible open task, the sweep calls DynamoDB `UpdateItem` with:

```
ConditionExpression:
  status = :open
  AND (attribute_not_exists(last_followup_at) OR last_followup_at < :cutoff)
  AND (attribute_not_exists(followup_count) OR followup_count < :max_total)
UpdateExpression:
  SET last_followup_at = :now, followup_count = if_not_exists(followup_count, :zero) + :one
```

- Claim succeeds → task joins this user's email.
- `ConditionalCheckFailedException` → skip, audit `skipped: cap_reached` (with reason: window or total).
- **One digest email per user per sweep** listing all claimed tasks.
- SES failure after claim → audit `send_failed`; no retry inside the window (errs toward not nagging).
- Cap window and max total come from environment settings: `FOLLOWUP_WINDOW_SECONDS` (86400 default; e.g. 120 for demo) and `FOLLOWUP_MAX_TOTAL` (3).
- EventBridge schedule: hourly by default (configurable).

## Options Considered

### Option 1: Check → send → update
- Pros: simple
- Cons: race condition, so overlapping sweeps double-send

### Option 2: Claim-first conditional update (chosen)
- Pros: atomic; no double-send by design; easy to test
- Cons: a failed send loses that reminder until the next window

Score: Option 1 3.2, **Option 2 4.8**.

## Consequences

### Positive
- Cap enforced by DynamoDB, not by LLM or timing luck
- Test: run sweep twice back-to-back (and concurrently) → assert exactly 1 email per task; run past window → second email; after 3 → none

### Negative
- Rare lost reminder on SES failure (acceptable)

### Follow-up Actions
- [ ] Task item attributes: `status, due_at, last_followup_at, followup_count` (Siva)
- [ ] Sweep Lambda IAM: `dynamodb:Query/UpdateItem` on tasks; `ses:SendEmail` scoped to the verified identity (Siva)
- [ ] Cap tests incl. concurrent double-sweep (Siva)

## Review Trigger

Any test or demo showing more emails than the cap allows.

---

## Plain-Language Summary

**What we decided**: Before sending a reminder, the system "reserves" it in the database in one step that only succeeds if the cap allows it. Only then does it send.
**What this means for the product**: At most one reminder per task per day (3 total), combined into one email per user. Never a duplicate.
**What this costs**: Nothing extra.
**What we're giving up**: If an email fails to send, that reminder waits for the next window.
**What would trigger a change**: Any extra email beyond the cap.
