# ADR-011: Serve the UI from private S3 through CloudFront, with the API under /api

**Date**: 2026-11-29
**Status**: Accepted
**Deciders**: Siva Yerasi
**Category**: Deployment
**Reversibility**: 🚪🚪 Two-way

## Context

The spec needs a thin `index.html` (user id, message, open-tasks panel). The org may block public S3 buckets. The page must call the chat API without cross-origin problems.

## Decision

- `index.html` in a **private S3 bucket** (Block Public Access on), deployed by CDK `BucketDeployment`.
- **CloudFront distribution** with **Origin Access Control** for S3 (default behaviour `/`).
- Second behaviour **`/api/*` → API Gateway HTTP API** origin (caching disabled, all methods, forward needed headers), so page and API share one origin. No CORS, and the page uses relative URLs.
- Origin read timeout 30 s (matches the API Gateway limit).

**Rationale:** owner preference (Siva).

## Options Considered

### Option 1: Lambda serves `index.html` via API Gateway
- Pros: fewest resources; fastest deploy
- Cons: not the owner's preferred setup

### Option 2: Private S3 + CloudFront, API under `/api` (chosen)
- Pros: owner preference; standard static-site pattern; private bucket; one origin
- Cons: +5–10 min per deploy/destroy (CloudFront)

## Consequences

### Positive
- Works with org-level S3 Block Public Access
- No CORS configuration

### Negative
- Slower `cdk deploy` / `cdk destroy`
- One more service in the stack (fresh-deploy timing in README)

### Follow-up Actions
- [ ] CDK: bucket (`RemovalPolicy.DESTROY`, `autoDeleteObjects`), OAC, distribution with `/api/*` behaviour (Siva)
- [ ] Output the CloudFront URL as the demo link (Siva)

## Review Trigger

CloudFront deploy time makes the grader's fresh deploy impractical.

---

## Plain-Language Summary

**What we decided**: The web page is stored privately in S3 and served through CloudFront; the assistant's API is reached through the same web address.
**What this means for the product**: One link for the demo; no browser cross-site errors.
**What this costs**: About $0.
**What we're giving up**: Deploys take 5–10 minutes longer.
**What would trigger a change**: If deploy time becomes a problem.
