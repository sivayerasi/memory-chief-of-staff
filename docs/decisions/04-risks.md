# Risks & Assumptions

**Date**: 2026-11-29 | **Author**: Siva Yerasi | **Status**: Complete

## Riskiest Bet

**R3: Claude follows the correctness rules every time.** Gate 2 needs "fresher fact wins with a note" and "follow-up cap" to hold on every run, including the live oral check. Mitigation: enforce both **in code** (deterministic timestamp ordering and conflict detection; cap checked in the sweep before SES is called), use the prompt only for wording, and prove both with an automated test.

## Risk Register

| # | Risk | Impact | Likelihood | Door | Mitigation | Owner |
|---|---|---|---|---|---|---|
| R1 | ChromaDB locks with concurrent writers | High | Known (proven) | 🚪🚪 | Design A (reserved concurrency 1 + retries) or C (Chroma server on EC2), decided in Decide | Siva |
| R2 | Claude Sonnet 4.6 not enabled / blocked in the org account | High | Medium | 🚪🚪 | Read-only Bedrock access check before Build; ask account admin if blocked | Siva |
| R3 | LLM doesn't reliably apply fresher-fact / no-invention / cap rules | High | Medium | 🚪🚪 | Rules in code + automated conflict/cap tests; prompt only for wording | Siva |
| R4 | SES sandbox: only verified recipients | Medium | Certain | 🚪🚪 | Verify demo email(s); sandbox is enough for the demo | Siva |
| R5 | Cold start + Claude latency near the 30 s API limit | Medium | Low | 🚪🚪 | 1–2 memory calls per message; optional keep-warm ping | Siva |
| R6 | Slow fresh deploy (1.7 GB image) during grading | Medium | Medium | 🚪🚪 | Rehearse a clean deploy; document timing in README | Siva |
| R7 | Unauthenticated URL abused → Bedrock cost spike | Medium | Low | 🚪🚪 | API Gateway throttling; AWS Budget alert at $20 | Siva |
| R8 | Resources left running (esp. EC2) → cost overrun | Medium | Medium | 🚪🚪 | Budget alert; `cdk destroy` after sessions | Siva |
| R9 | Timeline: baseline + all stretch, deadline unknown | High | Medium | 🚪🚪 | Baseline first; stretch only after baseline passes | Siva |
| R10 | Shared account: SSO expiry mid-deploy, stale credentials file, neighbours' resources | Low | Medium | 🚪🚪 | Credentials export workaround; re-login before long deploys; `siva-cos` prefix | Siva |

## Assumptions

- The ADV08 spec and score sheet won't change before submission.
- The grader accepts ChromaDB running on EFS or EC2, deployed by CDK.
- The grader accepts the SES sandbox (verified recipients) for the follow-up email demo.
- Test data only, so no real personal data.

## Dependencies

- AWS Bedrock (Claude Sonnet 4.6, `us-east-1`), SES, the org's SSO login
- Docker Desktop on the dev Mac (image builds)

## Open Questions

- Deadline (affects R9)
