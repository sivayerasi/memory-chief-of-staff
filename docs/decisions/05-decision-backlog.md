# Decision Backlog

**Date**: 2026-11-29 | **Author**: Siva Yerasi | **Status**: Resolved. All 16 decisions were made in the Decide phase (see `adr/`).

Outcome: D1 → ADR-001, D2 → 002, D3 → 003, D4 → 004, D5 → 005 (superseded by ADR-018: Step Functions removed), D6–D10 and D12–D16 → 006–016, D11 → ADR-011, plus ADR-017 (extra task tools). Original backlog below.

Each item became an ADR (short decision record) in the Decide phase. "Led by" is always Siva (solo).

| ID | Decision | Category | Priority | Door | Blocked by | Why it matters here |
|---|---|---|---|---|---|---|
| D1 | **Where ChromaDB runs**: A (EFS + memory Lambda, 1 copy) vs C (Chroma server on EC2) | Data / Compute | High | 🚪 | — | Load-depth stretch, cost ($0 vs ~$16/mo), fresh-deploy complexity. Explore proved A works; C untested. |
| D2 | **Memory routing**: Claude picks tools itself vs code router decides memory first vs hybrid | AI / Boundaries | High | 🚪🚪 | — | Core of criterion 1 (15 pts); audit log must show memory type per query |
| D3 | **Fresher-fact reconciliation**: at save time (mark older fact superseded) vs at recall time (sort by `saved_at`, note change) vs both | Data / AI | High | 🚪🚪 | D1 | Gate 2 + R1 (15 pts); riskiest bet R3 says enforce in code |
| D4 | **Follow-up cap mechanism**: DynamoDB conditional update on `last_followup_at` / `followup_count`; sweep schedule | Data / Integration | High | 🚪🚪 | D7 | Gate 2; must not double-send even if two sweeps overlap |
| D5 | **Orchestration**: agent loop inside Lambda vs Step Functions with `Retry`/`Catch` | Compute / Integration | High | 🚪 | D2 | Stretch +4; changes code structure, so decide early |
| D6 | **Episode store** for `recall_episodes`: DynamoDB vs ChromaDB | Data | Medium | 🚪🚪 | D1 | Spec allows either; DynamoDB avoids extra load on ChromaDB |
| D7 | **DynamoDB table design**: one table (single-table) vs separate tables for episodes, tasks, audit | Data | Medium | 🚪 | — | Simplicity vs query flexibility; affects `list_open_tasks` and audit queries |
| D8 | **Short-term memory across sessions**: request-only messages vs persisted session history | Data | Medium | 🚪🚪 | D7 | "Resume a multi-day task" exit check |
| D9 | **Escalation**: what "escalate when stuck" does (reply asking user, mark task blocked, email) | AI / UX | Medium | 🚪🚪 | D2 | Day-4 max-iterations pattern must be demonstrable |
| D10 | **Embedding model**: Chroma built-in ONNX MiniLM (in image) vs Bedrock Titan Embeddings | AI / Data | Medium | 🚪 | D1 | Image size (1.7 GB), cold start, VPC internet needs |
| D11 | **UI hosting**: `index.html` from S3 vs served by Lambda through API Gateway | Deployment | Low | 🚪🚪 | — | Simplicity; CORS |
| D12 | **Test harness**: tests against deployed stack vs local with mocks vs both | Testing | Medium | 🚪🚪 | D2, D3 | R3 (10 pts) needs a runnable automated conflict/cap test |
| D13 | **Observability**: metrics (memory misses, cap blocks, errors), dashboard, alarms | Observability | Low | 🚪🚪 | — | Stretch +1; also supports audit evidence |
| D14 | **Chaos approach**: fault-injection flags in code vs AWS Fault Injection Service | Testing | Low | 🚪🚪 | D5 | Stretch +3 |
| D15 | **Cost guardrails**: API Gateway throttling limits, AWS Budget alert | Security / Cost | Low | 🚪🚪 | — | R7, R8; $25/month cap |
| D16 | **Language and tooling**: Python 3.12 Lambdas + CDK in Python (as in spike) | Build | Low | 🚪 | — | Effectively decided in Explore; confirm |

## Already Decided (from Explore, treat as constraints)

- Split Lambdas: memory work inside the VPC, main Lambda outside. No NAT Gateway.
- Facts carry a `saved_at` timestamp; recall returns ≤ 5 facts.
- Region `us-east-1`, model `us.anthropic.claude-sonnet-4-6`, Bedrock via IAM.

## Suggested Order for Decide

D1 → D2 → D3 → D4 → D5 → D7 → D6 → D8 → D9 → D10 → D12 → rest

## Pre-Build Checks

- Bedrock access check for Claude Sonnet 4.6 (R2), read-only
- Verify demo email in SES (R4)
