# ADR-006 to ADR-016: Supporting decisions (batch)

**Date**: 2026-11-29 | **Status**: Accepted | **Deciders**: Siva Yerasi | **Reversibility**: 🚪🚪 Two-way (all)

Lower-priority decisions approved together. Each can be revisited on its own.

| ADR | Decision | Choice | Rationale | Review trigger |
|---|---|---|---|---|
| 006 | Episode store (`recall_episodes`) | **DynamoDB**, keyed by a Claude-normalised `action_key` (e.g. `email:ravi`), reusing existing keys | Keeps load off single-copy ChromaDB; exact key lookups are fast | Episodes missed due to key drift in tests |
| 007 | DynamoDB layout | **4 on-demand tables**: `tasks` (PK `user_id`, SK `task_id`; GSI `status`+`due_at` for the sweep), `episodes` (PK `user_id`, SK `action_key#ts`), `audit` (PK `user_id`, SK `ts#request_id`), `sessions` (PK `user_id`, SK `ts`, TTL) | Clear for a first project; each matches one tool | Query patterns don't fit |
| 008 | Short-term memory across sessions | **Persist last 10 messages per user**, TTL 7 days. A refresh does not clear it; the UI's **New conversation** button (`POST /api/session/reset`) deletes only the saved messages (facts, tasks, episodes kept) and is audited | Supports multi-day resume; makes short-term memory visible | Context too long or slow |
| 009 | Escalation when stuck | Reply "I'm stuck on X — here's what I have — what next?", set task `status=blocked` with reason, audit `escalated`. No email. | Demonstrable turn-cap pattern; no nagging | Grader expects a different escalation |
| 010 | Embedding model | **Chroma built-in ONNX all-MiniLM-L6-v2**, baked into the memory image | Proven in Explore; VPC has no internet; Titan would need a ~$7/mo endpoint | Recall quality poor in routing tests |
| 011 | UI hosting | *See ADR-011 (separate, under discussion)* | | |
| 012 | Test approach | **Both**: pytest locally with fakes + local step runner; integration harness against the deployed stack saving transcripts | Fast feedback + grader evidence (R3, transcripts) | — |
| 013 | Observability (stretch +1) | CloudWatch **EMF metrics** (`MemoryMiss`, `CapSkipped`, `Escalation`, `Errors`, `Latency`), **1 dashboard**, **3 alarms** → SNS email | Cheap; also audit evidence | — |
| 014 | Chaos (stretch +3) | **Test-mode fault-injection flags** per step: `memory_down`, `bedrock_timeout`, `dynamo_throttle`; harness reruns invariant tests under each | Free, deterministic; AWS FIS is overkill | — |
| 015 | Cost guardrails | HTTP API throttling **5 req/s, burst 10**; **AWS Budget alert at $20** (if the org allows; otherwise skip and rely on `cdk destroy`) | R7, R8; $25 cap | Spend > $15 in a month |
| 016 | Language and tooling | **Python 3.12** Lambdas, **CDK in Python** | Same as Explore spike | — |
