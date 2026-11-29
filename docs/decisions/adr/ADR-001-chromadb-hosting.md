# ADR-001: Host ChromaDB on EFS behind a single-copy memory Lambda

**Date**: 2026-11-29
**Status**: Accepted
**Deciders**: Siva Yerasi
**Category**: Data / Compute
**Reversibility**: 🚪🚪 Two-way (storage hidden behind the memory Lambda's save/recall interface)

## Context

The spec requires ChromaDB for long-term facts and a single `cdk deploy`. Lambda's local disk is wiped on shutdown. Explore (001, 002) proved that ChromaDB on EFS survives cold starts, but deadlocks when many Lambda copies write at once. With one copy (reserved concurrency 1), 30/30 facts were saved at 10 users. Constraints: ≤ $25/month, < 30 s replies, ≥ 5 concurrent users (stretch), correctness > cost > speed.

## Decision

Run ChromaDB (`PersistentClient`) inside a **memory Lambda** (container image, arm64, isolated VPC, no NAT) with its data on **EFS** at `/mnt/chroma`. Set **reserved concurrency = 1**. The main Lambda (outside the VPC) invokes it with retry + exponential backoff + jitter on `TooManyRequestsException`. The memory Lambda resets its Chroma client after any error, and the collection is created once before traffic.

## Options Considered

### Option A: EFS + single-copy memory Lambda (chosen)
- Pros: proven in Explore; ~$0 extra; least effort; reuses spike code
- Cons: requests queue under load (5 users ≈ 5–10 s extra for the last); caller retry logic required

### Option C: Chroma server on EC2 (private IP, called by memory Lambda)
- Pros: native concurrency; no queue; no stale in-memory index
- Cons: untested; ~$16/month (billed while idle); more CDK (bootstrap, health); single server is a single point of failure

Score (weights: correctness 30, cost 25, effort 20, speed 15, reversibility 10): **A 4.3**, C 3.2.

## Consequences

### Positive
- No new infrastructure beyond the spike; cost stays near $0
- Correctness proven for 5 and 10 concurrent users

### Negative
- Burst latency grows linearly with memory calls (~0.5–1 s each)
- Must keep memory calls per message to 1–2 to stay under 30 s

### Follow-up Actions
- [ ] Reserved concurrency 1 on memory Lambda in CDK (Siva)
- [ ] Retry/backoff wrapper in main Lambda (Siva)
- [ ] Client reset on error + collection bootstrap in memory Lambda (Siva)
- [ ] 5-user load test in Build (Siva)

## Review Trigger

Switch to Option C if the Build load test (≥ 5 users) shows any reply > 30 s or p95 > 10 s.

---

## Plain-Language Summary

**What we decided**: Facts are stored in ChromaDB on a shared AWS disk (EFS), and only one worker touches it at a time.
**What this means for the product**: Facts are never lost; with several users at once, some wait a few seconds.
**What this costs**: About $0 extra per month.
**What we're giving up**: Top speed under heavy load.
**What would trigger a change**: If the 5-user test is too slow, move ChromaDB to its own EC2 server (~$16/month).
