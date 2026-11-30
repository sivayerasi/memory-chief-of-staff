# Project Brief: Memory-Backed Personal Chief of Staff (ADV08)

**Date**: 2026-11-29 | **Author**: Siva Yerasi | **Status**: Final (updated 2026-11-30)

## Problem

A busy person hands off multi-day tasks and follow-ups. Ordinary chatbots forget everything between sessions, mix up old and new information, and either never follow up or nag. This assistant must remember across days, use the right memory for each question, prefer the fresher fact when facts conflict, and follow up proactively within a frequency cap.

## Target Users

One busy person delegating multi-day tasks and follow-ups. Unauthenticated demo, identified only by a user id typed into the form.

## Success Metrics

- All 8 exit-check items in the spec are ticked
- Baseline score ≥ 75/100, with **Gate 1** (≥3 of 4 reliability patterns working) and **Gate 2** (fresher-fact reconciliation and follow-up cap proven by a run or test) both = Y
- Stretch: aim for the full +10 (final up to 110)
- Oral check: every item can be demonstrated live

## Scope

### In Scope (MVP = baseline)
- Three memories: short-term (current messages), long-term facts (ChromaDB), episodic outcomes (DynamoDB)
- Five tools: `recall_facts`, `save_fact`, `recall_episodes`, `store_episode`, `list_open_tasks`
- Memory routing per query, multi-step planning across sessions
- Four reliability patterns: planning-turn cap with escalation, graceful memory miss ("no record yet"), no invented facts, audit log of memory type per query
- Fresher-fact-wins rule with a change note; follow-up frequency cap
- EventBridge follow-up sweep with SES email
- Thin `index.html` UI: user id, message, open-tasks panel
- API Gateway HTTP API → Lambda; Bedrock `converse()` via IAM (no API key)
- One-command `cdk deploy` for the whole stack, including ChromaDB and EventBridge
- Automated test harness for conflict reconciliation and follow-up cap; cross-session transcript
- README with architecture, memory-routing design, deploy and demo steps

### In Scope (stretch, after baseline passes)
- ~~Step Functions orchestration with `Retry` / `Catch` (+4)~~ Dropped on 2026-11-30 (ADR-018); the workflows run inside the Lambdas
- Chaos depth: invariant holds under failures injected at every step (+3)
- Load depth: routing stable with ≥5 concurrent users (+2)
- CloudWatch dashboards and alarms on emitted metrics (+1)

### Out of Scope
- User login / authentication
- Multi-region or high availability
- Production-scale traffic

## Constraints

| Constraint | Value | Flexibility |
|-----------|-------|-------------|
| Budget | ≤ $25/month AWS (incl. Bedrock) | Firm; tear down between demos |
| Timeline | Spec: 2–3 days baseline; ~4–5 days with all stretch | Deadline unknown |
| Team size | 1 (solo) | Fixed |
| Cloud | AWS account 705229834629, `us-east-1`, profile `infinitra-build` | Fixed |
| Model | `us.anthropic.claude-sonnet-4-6` via Bedrock | Fixed by spec |
| Long-term fact store | ChromaDB | Fixed by spec |
| Networking | No NAT Gateway | Firm (cost) |
| API reply time | ≤ 30 s (API Gateway HTTP API limit) | Hard limit |
| Shared account | Prefix `siva-cos`, tag `project=siva-cos` | Firm |

## Business Model

None. Course assignment (Infinitra Studio, Week 7, ADV08). "Value" is the grade.

## Findings Carried From Explore

- ChromaDB on EFS keeps facts across Lambda restarts (cold recall 3.7 s, warm 0.7 s)
- Many Lambda copies writing to ChromaDB on EFS deadlock; one copy at a time works (30/30 saved at 10 users)
- Split Lambdas avoid a NAT Gateway
- Details: `docs/explorations/explore.md`

## Open Questions

- Submission deadline: unknown.
- ~~Storage design A (EFS) or C (EC2)?~~ **Resolved:** A, see `adr/ADR-001-chromadb-hosting.md`.
- Load test (stretch, +2): not attempted; needs a higher Bedrock quota than the account's 10 requests/minute.

## Next Step

Section 2: Compliance and data. Confirm what data the demo stores and whether any rules apply.
