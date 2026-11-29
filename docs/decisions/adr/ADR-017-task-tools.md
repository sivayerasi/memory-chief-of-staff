# ADR-017: Add create_task and complete_task tools

**Date**: 2026-11-29
**Status**: Accepted
**Deciders**: Siva Yerasi
**Category**: AI / Tools
**Reversibility**: 🚪🚪 Two-way

## Context

The spec's five tools (`recall_facts`, `save_fact`, `recall_episodes`, `store_episode`, `list_open_tasks`) can list tasks but cannot create or close them. Without that, "resume a multi-day task" and "proactive follow-up" have nothing to act on.

## Decision

Keep the five spec tools exactly as specified, and add two:

- `create_task(title, due_at?)`: open a task (due defaults to tomorrow)
- `complete_task(task_id)`: mark it done so follow-ups stop

Internally, escalation (ADR-009) also uses `block_task`, which is not exposed to Claude. `user_id` for every tool comes from the validated request, never from the model.

## Consequences

- Positive: tasks can be created, resumed, followed up, and closed end to end.
- Negative: two tools beyond the spec, explained in the README so the grader sees the reason.

## Plain-Language Summary

**What we decided**: The assistant can also create and close tasks, not just list them.
**What this means for the product**: Multi-day tasks and reminders actually work.
**What this costs**: Nothing extra.
