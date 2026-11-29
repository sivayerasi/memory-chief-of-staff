# Define → Decide Handoff: Memory-Backed Personal Chief of Staff (ADV08)

**Date**: 2026-11-29 | **Owner**: Siva Yerasi (solo)

## Artifacts

| File | Summary |
|---|---|
| `00-project-brief.md` | Problem, user, success (≥ 75 + both gates + all stretch), scope, constraints |
| `01-compliance.md` | No regulations; test data only; 7 baseline controls |
| `02-stakeholders.md` | Siva (owner), grader (judge), build team B (shared account) |
| `03-nfr-targets.md` | 15 targets: p95 < 10 s, < 30 s hard, ≤ 5 turns, cap 1/24 h + 3 total, ≤ 5 facts |
| `04-risks.md` | 10 risks; riskiest = R3 (LLM must not be trusted alone for invariants) |
| `05-decision-backlog.md` | D1–D16 for Decide |
| `agent-specification.md` | Single agent, 5 tools, guardrails, eval criteria |
| `../explorations/explore.md` | Explore findings (EFS persistence works; concurrent writers deadlock) |

## Fixed Constraints

- AWS 705229834629, `us-east-1`, profile `infinitra-build`, prefix `siva-cos`
- Claude `us.anthropic.claude-sonnet-4-6` via Bedrock IAM (checked: ACTIVE)
- ChromaDB for facts; one `cdk deploy`; no API keys; no NAT Gateway
- Budget ≤ $25/month; API reply < 30 s
- Priorities: correctness > cost > speed

## Pre-Build Checks

- ✅ Bedrock converse works (0.7 s). IAM must allow the profile + us-east-1/us-east-2/us-west-2 model ARNs.
- ✅ SES: sandbox, `sivayerasi2@gmail.com` verified; shared quota 200/day, 1/s.

## Open

- Submission deadline unknown
