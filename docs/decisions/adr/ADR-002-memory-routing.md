# ADR-002: Hybrid memory routing (Claude decides, code enforces and logs)

**Date**: 2026-11-29
**Status**: Accepted
**Deciders**: Siva Yerasi
**Category**: AI / Boundaries
**Reversibility**: 🚪🚪 Two-way

## Context

Criterion 1 (15 pts) needs the assistant to route each query to the right memory (short-term, long-term, episodic). The audit log must show the memory type per query. Risk R3: an LLM alone may skip memory and invent facts.

## Decision

Each user message goes through:

1. **Route step**: one Bedrock `converse()` call with a forced tool `route_query` returning `{"memory": ["short_term"|"long_term"|"episodic"|"tasks"], "reason": str}`.
2. **Code** writes the routing decision to the audit table, then runs the chosen lookups (`recall_facts`, `recall_episodes`, `list_open_tasks`; short-term = current messages).
3. **Answer/plan loop**: Claude answers using only retrieved memory, and may call the 5 tools (≤ 5 turns total, then escalate). Every tool call is audited with its memory type.
4. **Guard**: if the lookups returned nothing for a needed memory, code makes the reply say "no record yet" for it. The system prompt forbids facts not in the retrieved context, and the test harness checks it.

## Options Considered

### Option 1: Claude-only tool use
- Pros: simplest; matches "brain decides"
- Cons: nondeterministic; can skip recall and invent facts

### Option 2: Code router (rules/keywords)
- Pros: deterministic, cheap
- Cons: brittle phrasing coverage; weak "agentic" fit for grading

### Option 3: Hybrid (chosen)
- Pros: agentic and auditable; invariants enforced in code; clear per-query evidence
- Cons: +1 short Claude call per message (~1–2 s, < $0.01)

Score: Option 1 3.2, Option 2 3.7, **Option 3 4.3**.

## Consequences

### Positive
- Audit log shows memory type + reason for every query (Gate 1 audit pattern, criterion 1)
- "No invented facts" is testable

### Negative
- Extra latency per message, counted inside NFR-1 (p95 < 10 s)

### Follow-up Actions
- [ ] Define `route_query` tool schema and routing test set (≥ 10 phrasings per memory type) (Siva)
- [ ] Audit record: `request_id, user_id, memory_types, reason, tools_called, hits/misses, ts` (Siva)

## Review Trigger

Routing accuracy below 90% on the routing test set, or p95 > 10 s caused by the route step.

---

## Plain-Language Summary

**What we decided**: Claude first states which memory a question needs; our code records that choice and fetches the memory; then Claude answers using only what was found.
**What this means for the product**: Answers come from real memory, and every choice is logged for the grader.
**What this costs**: One extra small AI call per message (about 1–2 seconds, under a cent).
**What we're giving up**: A little speed.
**What would trigger a change**: If routing picks the wrong memory too often in tests.
