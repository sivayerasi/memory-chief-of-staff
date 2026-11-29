# ADR-003: Fresher-fact reconciliation (label on save, code decides, sort as safety net)

**Date**: 2026-11-29
**Status**: Accepted
**Deciders**: Siva Yerasi
**Category**: Data / AI
**Reversibility**: 🚪🚪 Two-way

## Context

Gate 2 and R1/R3 (25 pts) require stale-vs-fresh conflicts to resolve toward the fresher fact, with a change note, and never mixed. Risk R3: don't rely on the LLM alone.

## Decision

**On `save_fact`:**
1. One Claude call (forced tool `label_fact`) returns `{subject, attribute, value}`. The prompt includes existing `(subject, attribute)` labels for this user and subject, so Claude reuses a label when the meaning matches. Subject and attribute are normalised (lowercase, trimmed).
2. Code finds **active** facts for the same `user_id + subject + attribute`. Each becomes `status=superseded`, with `superseded_by=<new id>` and `superseded_at`.
3. The new fact is stored with `status=active`, `saved_at` (UTC ISO), and `previous_value` / `previous_saved_at` when it replaced one.

**On `recall_facts`:**
1. Semantic search (≤ 5) over this user's facts, including superseded ones so the note is possible.
2. Code groups results by `(subject, attribute)`. Per group, the answer value is the newest `saved_at`; older entries are passed only as `changed_from` notes.
3. **Safety net:** if two **active** facts share a subject and Claude's labels differ, code still orders them by `saved_at` and marks the group `possible_conflict`, so the prompt says to prefer the newer one and note it.
4. Claude receives structured context such as `location: Mumbai (saved Wed 10:15; changed from Pune, saved Mon 09:02)` and only writes the sentence.

Facts are never deleted, only superseded (audit trail).

## Options Considered

### Option 1: Sort by date at recall; Claude reconciles
- Pros: simplest
- Cons: depends on Claude spotting same-topic facts

### Option 2: Label at save; code decides
- Pros: deterministic; testable
- Cons: label drift ("location" vs "office_city"); +1 Claude call per save

### Option 3: Both (chosen)
- Pros: two layers for a pass/fail gate; note comes from data
- Cons: slightly more code

Score: Option 1 3.0, Option 2 4.0, **Option 3 4.4**.

## Consequences

### Positive
- Winner chosen by code from timestamps, so the result is repeatable
- Automated test: save stale → save fresh → recall → assert fresh value + "changed from" note, stale value never presented as current

### Negative
- Extra Claude call per save (~1–2 s, < $0.01)
- Label quality affects layer 1; layer 2 covers misses

### Follow-up Actions
- [ ] `label_fact` tool schema + label-reuse prompt (Siva)
- [ ] Chroma metadata: `user_id, subject, attribute, value, status, saved_at, superseded_by, superseded_at, previous_value, previous_saved_at` (Siva)
- [ ] Conflict tests incl. label-drift case and same-second timestamps (Siva)

## Review Trigger

Any conflict test failure, or a demo answer presenting a stale value as current.

---

## Plain-Language Summary

**What we decided**: When a fact is saved, it's tagged with what it's about. If it replaces an older fact on the same thing, the old one is marked "replaced". When answering, code picks the newest and tells Claude what changed.
**What this means for the product**: "Where is Ravi?" says "Mumbai (updated from Pune)", every time.
**What this costs**: One small extra AI call when saving a fact.
**What we're giving up**: A bit of speed on saves.
**What would trigger a change**: Any test where the old fact wins.
