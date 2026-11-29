# Score Sheet — ADV08: Memory-Backed Personal Chief of Staff

**Pass:** ≥75/100 baseline **AND** Gate 1 = Y **AND** Gate 2 = Y. · Shape: full memory stack + orchestration (sync + EventBridge sweep) · Model `us.anthropic.claude-sonnet-4-6` / `us-east-1` · **Invariant: prefer fresher fact with a note; right memory per query; follow-up frequency cap**

`Student: ______________  Repo: ______________  Grader: ______  Date: ______  Demo: [ ]live [ ]rec  [ ]fresh cdk deploy`

### Gates — do first (any N ⇒ cannot pass, bonus forfeited)
| Gate | Pass? |
|------|-------|
| **G1 Reliability:** ≥3 of 4 Day-4 patterns present AND working | Y / N |
| **G2 Invariant proven:** a stale-vs-fresh conflict is reconciled toward the fresher fact (with a note) AND the follow-up frequency cap binds — by a run/test | Y / N |

### Part A — Core (55)
| # | Criterion | Check (full = all ticked) | Score |
|---|-----------|---------------------------|-------|
| 1 | **Memory-routing design** | short-term + long-term + episodic combined · routes each query to the right memory · plans multi-step tasks · orchestration applied | __/15 |
| 2 | **Tools & data contracts** | `recall_facts` `save_fact` `recall_episodes` `store_episode` `list_open_tasks` · precise schemas · timestamped facts | __/10 |
| 3 | **Day-4 reliability** *(Gate 1)* | planning-turn cap → escalate · memory miss degrades ("no record yet") · no invented facts · audit log of memory type per query | __/15 |
| 4 | **CDK deploy** | `cdk deploy` whole stack (incl. ChromaDB + EventBridge) · Bedrock via IAM · **no API key** | __/10 |
| 5 | **README + diagram** | architecture + **memory-routing** design · deploy + demo steps | __/5 |

### Part B — Resilience (45) — the correctness/cross-session score
| # | Criterion | Check (evidence required, not claims) | Score |
|---|-----------|---------------------------------------|-------|
| R1 | **Invariant under stress** *(Gate 2)* | stale vs fresh conflict resolved toward the **fresher fact with a note** (not mixed); correct memory type per query; proactive follow-ups respect a **frequency cap** — shown | __/15 |
| R2 | **Failure handling** | memory miss degrades gracefully, logged · resumes a multi-day task across sessions · no invented facts · no unlogged crash | __/12 |
| R3 | **Automated conflict/cap test** *(Gate 2)* | harness asserts fresher-fact reconciliation + a capped follow-up (no nagging) · cross-session resume transcript · runnable | __/10 |
| R4 | **Resource awareness** | planning-turn cap binds · follow-up **frequency cap** binds · recall bounded | __/8 |

`Patterns working (crit 3): __/4     CORE: ___/55   RESILIENCE: ___/45   BASELINE: ___/100  (pass ≥75 AND G1=Y AND G2=Y)`

Bands: full / ~70% core, ~60% resilience / ≤40%. Crit 3: all 4 demoed=15 · 3 of 4=~10 · ≤2=Gate 1 fails.

### Part C — Stretch (cap +10, baseline must pass first)
| Stretch | For ADV08 | Earned |
|---------|-----------|--------|
| Step Functions orchestration with `Retry`/`Catch` | optional | __/4 |
| Chaos depth — invariant holds under failures injected at every step | applicable | __/3 |
| Load depth — routing stable under N≥5 concurrent users | applicable | __/2 |
| CloudWatch dashboards / alarms on emitted metrics | optional | __/1 |

`STRETCH (capped +10): __/10        FINAL: ___/110     Pass: Y / N`

### Notes / follow-ups
`____________________________________________________________________`
`____________________________________________________________________`

### Oral check (tick covered)
Design: [ ] which memory for which query [ ] how plans span sessions ·
Tools: [ ] `save_fact` timestamp [ ] `list_open_tasks` for follow-ups ·
Reliability: [ ] force a memory miss → "no record yet" [ ] audit shows memory-type routing ·
Invariant: [ ] feed a fresher conflicting fact → prefers fresh + notes change [ ] follow-up cap stops nagging ·
AWS: [ ] Bedrock auth/no key [ ] fresh deploy incl EventBridge [ ] SES follow-up email ·
Understanding: [ ] hardest/faked part [ ] when would it mix stale + fresh wrongly

*Infinitra Studio · Week 7 · ADV08*
