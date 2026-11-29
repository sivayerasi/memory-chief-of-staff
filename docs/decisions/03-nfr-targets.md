# Non-Functional Requirements (Quality Targets)

**Date**: 2026-11-29 | **Author**: Siva Yerasi | **Status**: Complete

## Priorities (when targets conflict)

1. **Correctness**: fresher fact wins with a note, no invented facts, follow-up cap respected (Gate 2)
2. **Cost**: ≤ $25/month
3. **Speed**: fast replies

## Targets

| ID | Area | Target | How we check | Source |
|---|---|---|---|---|
| NFR-1 | Chat reply time | p95 < 10 s | Timing in test harness | Claude ~3–8 s + 1–2 memory calls |
| NFR-2 | Hard reply limit | Always < 30 s | Load test: no API Gateway timeouts | API Gateway HTTP API limit |
| NFR-3 | Memory recall | < 1 s warm, < 4 s cold | Spike/harness timings | Explore: 0.7 s warm, 3.7 s cold |
| NFR-4 | Concurrent users | 5–10 at once, 0 missing facts, 0 cross-user leaks | Load test (stretch R4 / load depth) | Explore sprint 2 |
| NFR-5 | Planning turns | ≤ 5 per message, then escalate | Unit test forcing a stuck plan | Spec Day-4 "max iterations" |
| NFR-6 | Follow-up cap | ≤ 1 email per task per 24 h; ≤ 3 total per task | Harness runs the sweep twice, asserts 1 email | Spec invariant, Gate 2 |
| NFR-7 | Recall bound | ≤ 5 facts per `recall_facts` | Code + test | Score sheet R4. 5 (not 3) so stale and fresh facts both return for reconciliation |
| NFR-8 | Fresher-fact reconciliation | 100% of seeded conflicts resolved to the newest `saved_at`, with a change note | Automated conflict test | Gate 2, R1, R3 |
| NFR-9 | No invented facts | 0 answers state a fact absent from memory | Harness: questions with no stored fact must say "no record yet" | Spec guardrail |
| NFR-10 | Audit coverage | 100% of queries log memory type(s) consulted | Audit table check in tests | Spec Day-4 audit log |
| NFR-11 | Availability | Best effort; must work during demo | Fresh `cdk deploy` before demo | Demo, not a live service |
| NFR-12 | Data durability | No loss while stack runs; deleted on `cdk destroy` | Cross-session resume test | Spec "resume multi-day task" |
| NFR-13 | Cost | ≤ $25/month incl. Bedrock | AWS Budget alert at $20 | Budget |
| NFR-14 | Security | No login (spec); IAM roles only; no API keys; least privilege | CDK review | Spec + CR-2/CR-3 |
| NFR-15 | Deploy | One `cdk deploy` stands up the whole stack | Fresh deploy in clean state | Spec exit check |

## Degraded Behaviour

- Memory unreachable or empty → reply "no record yet" (or "couldn't check memory right now"), log it, never crash.
- Memory Lambda busy (throttled) → caller retries with backoff, then degrades as above.
- Claude timeout → return a friendly error; no partial or invented answer.

## Open Questions

- Storage design A vs C affects NFR-3 and NFR-4 (C expected faster under load).
