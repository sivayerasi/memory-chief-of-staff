# Agent Specification

**Date**: 2026-11-29 | **Author**: Siva Yerasi | **Status**: Implemented (see README and ADR-002, ADR-009, ADR-017)

## Architecture

- **Pattern**: Single agent with tools, plus a scheduled follow-up sweep (not an agent; code + optional LLM wording)
- **Framework**: decided in Decide (D2, D5)
- **Agent count**: 1

## Agents

### chief-of-staff

- **Purpose**: Plan and track a busy person's multi-day tasks, using the right memory for each question.
- **Authority**: Autonomous for memory reads and writes; follow-up emails only via the capped sweep
- **Model**: `us.anthropic.claude-sonnet-4-6` (Bedrock `converse()`, IAM role)
- **Capabilities**: answer from memory, save facts, record outcomes, plan multi-step tasks, list open tasks, resume tasks across sessions
- **Exclusions**: never state a fact not in memory; never mix a stale fact with a fresher one; never send email outside the sweep and cap; never exceed 5 planning turns
- **Tools**: `recall_facts`, `save_fact`, `recall_episodes`, `store_episode`, `list_open_tasks`

## Tools

| Tool | Purpose | Input | Side Effects | Rollback | Failure → |
|------|---------|-------|--------------|----------|-----------|
| `recall_facts` | Semantic recall of long-term facts (≤ 5) | `query: string` | No | n/a | "no record yet", logged |
| `save_fact` | Store a durable fact with `saved_at` | `text: string` | Writes ChromaDB | Supersede, no delete | Retry with backoff, then report failure |
| `recall_episodes` | Outcomes of past actions | `action: string` | No | n/a | "no record yet", logged |
| `store_episode` | Save action + outcome + success | `action`, `outcome`, `success: bool` | Writes DynamoDB | No | Retry, then report |
| `list_open_tasks` | Unresolved tasks for a user | `user_id: string` | No | n/a | Empty list + note |

> **Added after Decide (ADR-017):** `create_task(title, due_at?)` and `complete_task(task_id)`, so tasks can be created and closed. The five spec tools keep their required inputs; `save_fact` and the episode tools also accept optional labels / `action_key`. Lookups are limited to the memory types the router chose.

## State & Routing

- **Routing type**: conditional (which memory per query; mechanism = D2)
- **Max loops**: 5 planning turns, then escalate (D9)
- **Shared state**: current messages, `user_id`, open tasks

## Guardrails

| Category | Requirement |
|----------|-------------|
| Cost ceiling | ~$0.05 per request (Sonnet, ≤ 5 turns, short context) |
| Time ceiling | < 30 s hard (API Gateway); target p95 < 10 s |
| Human approval required | None (demo). Emails limited by sweep + cap + SES sandbox. |
| Content filters | No invented facts; facts must cite memory; input length/required-field validation |
| Escalation triggers | Turn cap reached; repeated tool failure; conflicting facts that can't be ordered |

## Evaluation Criteria

- **Task success**: answer uses the correct memory type, is consistent with the freshest stored fact, and is logged in the audit log
- **Minimum accuracy**: 100% on seeded conflict and cap tests (Gate 2); ≥ 90% correct memory routing on the routing test set
- **Quality dimensions** (ranked): accuracy, safety, latency
- **Golden dataset source**: hand-written scenarios (routing, conflict, miss, resume, cap)

### Acceptable Failure Modes
- "No record yet" when memory has nothing
- Escalation message when stuck or memory is unavailable

### Unacceptable Failure Modes
- ⛔ Stating a fact absent from memory
- ⛔ Answering with the stale fact when a fresher one exists, or mixing both
- ⛔ More follow-up emails than the cap allows
- ⛔ Unlogged crash; showing one user's facts to another user id

## Governance

| Requirement | Value |
|-------------|-------|
| Owner | Siva Yerasi |
| Log level | All actions (every tool call + memory type) in the audit table |
| Retention | Until `cdk destroy` (demo) |
| Regulatory | Minimal (course demo) |
| Modification control | Siva only |
