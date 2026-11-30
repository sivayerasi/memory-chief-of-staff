# Workflow: how a request and a follow-up run, step by step

Two workflows run **inside the Lambdas**, in plain code (`src/app/workflow.py`, ADR-018; they used to run in AWS Step Functions). Each step is one small function, grouped by job in `src/app/` (`guardrails.py`, `agent.py`, `audit.py`, `followups.py`). Every step receives one shared bundle of data (the **state**), adds to it, and passes it on.

| Workflow | Starts when | Runs in | Time limit |
|---|---|---|---|
| **Chat** | The browser sends `POST /api/chat` | Chat Lambda `siva-cos-steps` (the page waits for the reply) | 29 s (API Gateway allows 30 s). Work budget 22 s. |
| **Follow-up sweep** | EventBridge timer, every hour (at :33) | Follow-up Lambda `siva-cos-followups` | 5 min |

---

## 1. Chat workflow

```mermaid
flowchart TD
    A([Browser sends a message]) --> V[1 Validate]
    V -->|valid| R[2 Route]
    V -->|InvalidInput| X1[/Friendly error reply/]
    R --> F[3 FetchMemory]
    F --> T[4 AgentTurn]
    T --> C{5 Done, cap or time?}
    C -->|Claude has finished| G[7 Guard]
    C -->|cap reached, or under 8 s left| E[6 Escalate]
    C -->|Claude asked for tools, under the cap| T
    E --> G
    G --> AU[8 Audit]
    AU --> RE[9 Reply]
    RE --> Z([Browser shows the reply])
    R & F & T & E & G & AU & RE -.->|any other error| AF[Failure path: audit_failure]
    AF --> DR[/Honest degraded reply/]
```

**Time budget:** each request has 22 s of work inside the 29 s Lambda limit. A Claude call is capped at 12 s and Claude retries stop at the deadline. The loop never starts a new agent turn with under 8 s left, and the guard skips its Claude check with under 6 s left. Memory: one retry (after 1 s) if the memory Lambda is busy, on every step.

### Step 1: Validate (`guardrails.py`, `validate`)
| | |
|---|---|
| **Inputs** | The request body: `user_id`, `message`. Optional: `max_turns`, `faults`, `chaos_token`. |
| **Process** | Checks `user_id` against `^[A-Za-z0-9_.@-]{1,64}$` and the message is 1–2000 characters. `max_turns` may only be **lowered** (1–5), never raised. `faults` are accepted only with the secret chaos token. Sets a 25 s deadline and creates a new `request_id`. |
| **Outputs** | A fresh state: `request_id`, `user_id`, `message`, `received_at`, `deadline_ms`, `turns=0`, `max_turns`, `done=false`, `tools_called=[]`, `faults`. |
| **Decisions** | Valid input goes to Route. Invalid input takes the `InvalidInput` branch. |
| **Errors** | `InvalidInput` returns "Invalid input…" with only the error message (no stack trace). Any other error goes to the failure path. |

### Step 2: Route (`agent.py`, `route`)
| | |
|---|---|
| **Inputs** | `message`. |
| **Process** | Claude is forced to call `route_query` and say which memory types are needed and why. Code keeps only known types (`short_term`, `long_term`, `episodic`, `tasks`) and removes duplicates. The prompt says: one memory named means only that one; a broad question means all. |
| **Outputs** | `state.route = {memory: [...], reason, fallback}`. |
| **Decisions** | Specific question → one memory. Broad question → all four. Claude unavailable, busy, or empty answer → **fallback to all four** (and a `RouteFallback` metric). |
| **Errors** | A Claude failure never stops the request; it falls back. An injected `route` fault also falls back. |

### Step 3: FetchMemory (`agent.py`, `fetch_memory`)
| | |
|---|---|
| **Inputs** | `route.memory`, `user_id`, `message`. |
| **Process** | For each chosen type: **short_term** = last 10 saved messages (DynamoDB `sessions`). **long_term** = ChromaDB recall of at most 5 facts through the memory Lambda, then `reconcile.py` picks the newest per topic and adds "changed from" notes. **episodic** = latest 10 outcomes plus the existing action keys (DynamoDB, no Claude call). **tasks** = the user's open and blocked tasks. |
| **Outputs** | `state.memory = {type: {status, items, labels/keys}}`. Each type is marked **hit**, **miss**, or **unavailable**. |
| **Decisions** | Per type: something found (hit), nothing stored (miss, so the prompt says "no record yet"), or lookup failed (unavailable, so the prompt says "couldn't check"). |
| **Errors** | A failing lookup (memory Lambda down, DynamoDB error, injected fault) becomes `unavailable` for that type only. It never crashes the chat. The memory Lambda client retries a busy worker up to 6 times with growing waits. |

### Step 4: AgentTurn (`agent.py`, `agent_turn`)
| | |
|---|---|
| **Inputs** | The state, including the fetched memory; the conversation so far; 7 tool definitions. |
| **Process** | One Claude call with the memory text and the user's message. If Claude asks for tools they run now. **Lookup tools** (`recall_facts`, `recall_episodes`, `list_open_tasks`) run **only for memory types the router chose**. **Write tools** (`save_fact`, `store_episode`, `create_task`, `complete_task`) always run. `user_id` always comes from the request, never from Claude. Each call counts as one turn. Tool results are cut at 6000 characters. |
| **Outputs** | `answer` (latest text), `tools_called` (each with its memory type and ok/blocked), `turns + 1`, `done`. |
| **Decisions** | Claude finishes (`done=true`) or asks for tools (`done=false`, so the loop continues). A lookup outside the route is **blocked**: it returns "not consulted for this question" and is logged. |
| **Errors** | Claude busy: retried with waits until the 25 s deadline, then the failure path. A tool fails: Claude gets "unavailable, do not guess" and carries on. A save fails: the answer says it couldn't save. |

### Step 5: Done, turn cap, or time (a decision in the loop, `workflow.py`)
| | |
|---|---|
| **Inputs** | `done`, `turns`, `max_turns`. |
| **Process** | Before each agent turn: is less than 8 s of the budget left? After it: is `done` set, or has `turns` reached `max_turns`? |
| **Outputs** | The next step. |
| **Decisions** | `done` → Guard. Cap reached, or under 8 s left → Escalate ("I'm stuck…" or "I ran out of time…"). Otherwise → AgentTurn again. The default cap is **5**. |
| **Errors** | None. |

### Step 6: Escalate (`guardrails.py`, `escalate`)
| | |
|---|---|
| **Inputs** | `turns`, the partial `answer`, `task_ids` touched in this request. |
| **Process** | Marks the touched tasks **blocked** with a reason. Builds "I'm stuck after N planning step(s)…" (or "I ran out of time after N planning step(s)…") "…and stopped to avoid guessing. What would you like me to do next?". No email is sent. |
| **Outputs** | New `answer`, `escalated=true`, `blocked_tasks`, `done=true`. Emits the `Escalation` metric. |
| **Decisions** | None. It always ends the loop. |
| **Errors** | If blocking a task fails, it carries on, because the user must still get a reply. |

### Step 7: Guard (`guardrails.py`, `guard`)
| | |
|---|---|
| **Inputs** | `route`, each memory's status, `answer`, whether anything was written, whether a lookup found anything, `escalated`. |
| **Process** | The answer is **risky** if every fact-type memory needed came back miss or unavailable, nothing was written, no lookup found anything, and it's not an escalation. Only then, Claude runs a grounding check (`check_grounding`) listing claims that memory doesn't support. If memory was **unavailable**, a note is added: "I couldn't check your … right now". |
| **Outputs** | `state.guard = {checked, replaced, unsupported}`. Possibly a new answer: "No record yet. I don't have any stored … so I won't guess." |
| **Decisions** | Not risky → pass through. Risky and grounded → keep. Risky and unsupported claims → **replace**. |
| **Errors** | If the grounding check fails or Claude is busy, the guard is **conservative**: it replaces the answer unless it already says "no record". |

### Step 8: Audit (`audit.py`, `audit`)
| | |
|---|---|
| **Inputs** | The whole state. |
| **Process** | Writes one record to the audit table (`kind=chat`): message, memory types and reason, router fallback, hit/miss per type, hits count, every tool with its memory type, turns, escalation, blocked tasks, guard result, faults. Saves your message and the reply to the `sessions` table (kept 7 days). Emits metrics. |
| **Outputs** | `audited=true`; metrics `ChatCompleted`, `ChatTurns`, `ChatLatencyMs`. |
| **Decisions** | None. |
| **Errors** | A database write failure goes to the failure path, which logs the failure and replies honestly. |

### Step 9: Reply (`workflow.py`, `reply`)
| | |
|---|---|
| **Inputs** | The state. |
| **Process** | Builds the JSON the page shows. |
| **Outputs** | `request_id`, `reply`, `memory_used`, `memory_status`, `route_reason`, `tools_called`, `turns`, `escalated`. |
| **Decisions** | None. |
| **Errors** | Any failure goes to the failure path. |

### Failure path: AuditFailure (`audit.py`, `audit_failure`)
| | |
|---|---|
| **Inputs** | The state so far, plus the error name and cause (built by `workflow.py` when a step raises). |
| **Process** | Writes an audit record (`kind=chat_failed`) with the error, the faults, and whatever memory and tool information exists. Emits `ChatDegraded`. |
| **Outputs** | "Sorry, I couldn't complete that right now. I haven't guessed anything. Please try again." with `degraded=true`. |
| **Decisions** | None. |
| **Errors** | If even this step fails, a fixed reply with the same wording is returned. So **every request ends with an answer**, and almost every failure leaves a log record. |

---

## 2. Follow-up sweep workflow

```mermaid
flowchart TD
    S([EventBridge timer, hourly]) --> L[1 ListDueTasks]
    L --> CL[2 ClaimTask, one per due task]
    CL --> GR[3 GroupByUser]
    GR --> SE[4 SendDigest, one per user]
    SE --> AS[5 AuditSweep]
    CL -->|window or total cap| SK[/Skipped and logged/]
    L & CL & GR & SE & AS -.->|any error| SF[Failure path: AuditSweepFailure]
```

### Step 1: ListDueTasks (`followups.py`)
| | |
|---|---|
| **Inputs** | Optionally `user_ids` (tests only) and chaos faults with the token. |
| **Process** | Queries the `by_status_due` index for `open` and `blocked` tasks whose `due_at` is today or earlier. At most 100 per run. |
| **Outputs** | `tasks[]` and `started_at`. |
| **Decisions** | No due tasks → an empty list, and the run finishes with nothing sent. |
| **Errors** | A database error goes to the failure path. |

### Step 2: ClaimTask (runs once per task, one after another)
| | |
|---|---|
| **Inputs** | One task. |
| **Process** | One **conditional DynamoDB update**: set `last_followup_at = now` and `followup_count + 1`, **only if** the task is open or blocked, **and** no follow-up went out in the last 24 hours, **and** fewer than 3 were sent. The database decides atomically, so two overlapping sweeps cannot both win. |
| **Outputs** | `claimed` true or false, and the reason: `claimed`, `window`, `total_cap`, or `not_open`. An audit record (`followup_claim`) and a metric. |
| **Decisions** | Condition met → claimed. Not met → skipped, with the reason logged. |
| **Errors** | A failed condition is normal and is **not an error**. Other database errors go to the failure path. A fault injected here sends nothing. |

### Step 3: GroupByUser
| | |
|---|---|
| **Inputs** | All claim results. |
| **Process** | Keeps only claimed tasks and groups them by user. |
| **Outputs** | `digests[]`, one per user, so a user gets one email however many tasks are due. |
| **Decisions** | No claims → no digests. |
| **Errors** | Goes to the failure path. |

### Step 4: SendDigest (one user at a time)
| | |
|---|---|
| **Inputs** | One digest (user and task list). |
| **Process** | Sends one SES email to the verified address: "Follow-up: N open task(s) for <user>", with each title, due date, and "reminder k of 3". |
| **Outputs** | `sent` true or false, `message_id`; an audit record (`followup_email`); a metric. |
| **Decisions** | Sent, or failed. |
| **Errors** | If SES fails, the failure is **recorded and not retried inside the window**. The design errs toward not nagging, so a failed email waits for the next day. |

### Step 5: AuditSweep
| | |
|---|---|
| **Inputs** | Claims and send results. |
| **Process** | Counts due, claimed, skipped (window), skipped (total cap), emails sent, and emails failed. |
| **Outputs** | One summary record (`kind=sweep`). |
| **Decisions** | None. |
| **Errors** | Failure path. |

### Failure path: AuditSweepFailure
| | |
|---|---|
| **Inputs** | The error and what had happened so far. |
| **Process** | Writes a `sweep_failed` audit record (error, faults, claimed so far, emails sent so far) and emits `SweepFailed`. |
| **Outputs** | The execution ends cleanly, with the failure logged. |
| **Decisions** | None. |
| **Errors** | If logging itself fails, the run still ends without crashing. |

---

## 3. Rules that hold across both workflows
| Rule | Where it is enforced |
|---|---|
| The newer fact wins, with a "changed from" note | `reconcile.py` (code picks the winner by `saved_at`) |
| No invented facts | The prompt, plus the Guard step |
| Lookups only in the routed memory | `agent.py` (`agent_turn`) |
| At most 5 planning turns, and no new turn when time is short | The loop in `workflow.py` |
| At most 1 follow-up per task per day, and 3 in total | The conditional update in ClaimTask |
| No request ends without an answer or a log | The failure paths |
| `user_id` comes from the request, never from Claude | `agent.py` / `tools.py` |
