# Mini-Project Spec: Memory-Backed Personal Chief of Staff

> **Week 7** · **Owner:** [Siva Yerasi]
> **Build budget:** 2–3 days · **Difficulty:** High
> **Deliverable:** A deployed assistant that combines all three memory types — short-term (current task), long-term (facts/preferences), episodic (what worked) — to plan across sessions and proactively follow up.

---

## 1. Goal & User Outcome

**Who uses it:** A busy person delegating multi-day tasks and follow-ups to an assistant.

**What they get:** An assistant that resumes work across days, uses the right memory for each question, reconciles stale facts, and proactively surfaces follow-ups without nagging.

**How they trigger it:**
- [x] Web form (API Gateway HTTP API → Lambda)
- [ ] File dropped in S3
- [x] Scheduled run (EventBridge cron — proactive follow-up sweep)

**How they receive results:**
- [x] Rendered on the page (sync)
- [x] Outbound email via SES (proactive follow-ups)

---

## 2. Agent Design (Day 1)

| Part | This project |
|------|--------------|
| **Brain** (LLM + system prompt) | Decides which memory to consult per query; plans multi-step tasks |
| **Tools** (Hands) | `recall_facts`, `save_fact`, `recall_episodes`, `store_episode`, `list_open_tasks` |
| **Memory** (Notebook) | short-term messages + long-term ChromaDB facts + episodic store (outcomes) |
| **Skills** (Playbook) | Route query to correct memory → reconcile conflicts → plan → follow up |

**Pattern(s) applied:** Full memory stack (Day 2) combined with orchestration (Day 6).

---

## 3. Tools (Days 2–3)

| Tool name | What it does | Real API or mock? | Input schema (fields) |
|-----------|--------------|-------------------|-----------------------|
| `recall_facts` | Semantic recall of long-term facts/preferences | ChromaDB | `query: string` |
| `save_fact` | Store a durable fact with a timestamp | ChromaDB | `text: string` |
| `recall_episodes` | Recall outcomes of past actions | DynamoDB/ChromaDB | `action: string` |
| `store_episode` | Save an action + outcome + success | DynamoDB | `action: string`, `outcome: string`, `success: bool` |
| `list_open_tasks` | Return unresolved tasks for follow-up | DynamoDB | `user_id: string` |

---

## 4. Reliability & Guardrails (Day 4) — **Baseline, not optional**

- [x] **Max iterations** — planning turns capped; escalates when stuck.
- [x] **Error recovery** — a memory miss degrades gracefully ("no record yet").
- [x] **Guardrails** — input validated; output must not invent facts absent from memory.
- [x] **Audit log** — which memory type was consulted per query, logged.

**Project-specific guardrail rule (correctness invariant):** When a stored fact conflicts with a fresher one, the assistant must **prefer the fresher fact and note the change** rather than mixing them. Proactive follow-ups must respect a frequency cap (no nagging).

---

## 5. AWS Architecture (Day 6) — **Baseline**

| Service | Used for | Baseline / Stretch |
|---------|----------|--------------------|
| **Lambda** | assistant handler + follow-up sweep | Baseline |
| **Bedrock** (`converse()`) | Claude via IAM role | Baseline |
| **API Gateway (HTTP API)** | front door | Baseline |
| **IAM** | Bedrock permissions | Baseline |
| **CDK** | one-command deploy | Baseline |
| **DynamoDB** | episodes, open tasks, audit log | Baseline |
| **ChromaDB** | long-term facts/preferences | Baseline |
| **EventBridge** | proactive follow-up schedule | Baseline |
| **SES** | follow-up emails | Baseline |

**Model ID:** `us.anthropic.claude-sonnet-4-6` · **Region:** `us-east-1`.

---

## 6. Thin UI

**Form fields the user fills:** user id, a message/task; a panel lists open tasks.

- [x] **Sync:** reply renders; open tasks panel updates.

> Unauthenticated demo.

---

## 7. Exit Check (high bar)

- [ ] Assistant **resumes a multi-day task** using prior-session memory
- [ ] It consults the **right memory type** per query (shown in the audit log)
- [ ] A **stale vs fresh fact conflict** is reconciled toward the fresher fact, with a note
- [ ] Proactive follow-up fires on schedule and respects the frequency cap
- [ ] All four Day-4 reliability patterns demonstrated
- [ ] `cdk deploy` stands up the whole stack
- [ ] README: memory-routing design, deploy + demo steps
- [ ] Code pushed to GitHub

---

## 8. Submission

- [ ] GitHub repo (CDK + Lambda + `index.html`)
- [ ] README as above
- [ ] Transcript showing cross-session resume + a reconciled fact conflict
- [ ] Audit log showing memory-type routing

---

*Infinitra Studio · Week 7 · Mini-Project Spec (Advanced)*
