# Explore Phase Summary: Memory-Backed Personal Chief of Staff (ADV08)

> **Note:** the experiment's test scripts are in `docs/explorations/scripts/`. The rest of the experiment code (`spike/efs-chroma/`: CDK stack and Lambda) was removed from the tree after Explore and is preserved in git history: `git show 3242c2e:spike/efs-chroma/<file>`, or `git checkout 3242c2e -- spike` to restore it.

**Owner:** Siva Yerasi · **Mode:** solo · **AWS account:** 705229834629 (`infinitra-build`, us-east-1)
**Date:** 2026-11-29 · **Status:** Explore complete. Storage design chosen (pending your pick of option A–D).

Detailed records:
- [001-chromadb-on-efs-lambda.md](001-chromadb-on-efs-lambda.md): does a fact survive a Lambda restart?
- [002-chromadb-efs-concurrent-users.md](002-chromadb-efs-concurrent-users.md): what happens with many users at once?

---

## 1. Why we explored

The spec says long-term facts must be stored in **ChromaDB**, and the assistant must remember them **across days**. The spec does not say **where ChromaDB runs**. Our code runs on **AWS Lambda**, and Lambda's disk is wiped when a worker shuts down. If ChromaDB keeps its files there, the assistant forgets everything.

So the riskiest unknown was: **can ChromaDB keep facts safely in AWS?** We tested that before building anything.

---

## 2. Concepts learned

| Term | Simple meaning | Why it matters here |
|---|---|---|
| **Lambda** | AWS code that runs on demand. AWS starts a "worker" (copy) per request and shuts it down later. | Our assistant code runs here. |
| **Worker / copy** | One running instance of a Lambda function. AWS starts more copies automatically when many requests arrive together. | Many copies writing to ChromaDB at once caused the failure in test 2. |
| **Cold start / warm start** | Cold: a brand-new worker starts (slower). Warm: an existing worker is reused (faster). | Cold recall took 3.7 s, warm 0.7 s. |
| **`/tmp`** | Lambda's small temporary disk. Erased when the worker stops. | Not safe for facts. |
| **ChromaDB** | A **vector database** that searches by *meaning*. "Where is Ravi?" finds "Ravi moved to Mumbai". | The spec requires it for `recall_facts` / `save_fact`. |
| **DynamoDB** | AWS key-value database. Fast exact lookups ("all open tasks for user 42"). | Used for episodes, open tasks, audit log, follow-up cap. |
| **Embedding** | A sentence turned into numbers that represent its meaning. | How ChromaDB matches similar sentences. |
| **S3** | AWS file storage. | Option: copy ChromaDB files in and out every call. Slow for large data, unsafe with many users. |
| **EFS** | A shared network disk Lambda can mount like a folder (`/mnt/chroma`). Files survive worker shutdowns. | **Chosen** place for ChromaDB's files. |
| **VPC** | Your own private network in AWS. No internet by default. | EFS lives inside a VPC, so the memory Lambda must be in it too. |
| **NAT Gateway** | A "gate" that gives a VPC internet access. **About $33 a month**, billed even when idle. | Avoided completely by splitting into two Lambdas. |
| **VPC endpoint** | A private door from the VPC to one AWS service. About $7 a month each (DynamoDB's is free). | Not needed in our design. |
| **Container image** | A packaged "tiffin box": mini Linux, Python, ChromaDB, the AI model, and our code. Up to 10 GB (a zip allows only 250 MB). | ChromaDB is too big for a zip. Still a normal Lambda, not an always-on server. |
| **ECR** | AWS storage for container images. | CDK uploads our image here. |
| **Reserved concurrency** | A Lambda setting that caps how many copies may run at once. | Set to **1** so only one copy touches ChromaDB at a time. |

---

## 3. Options we compared for storing ChromaDB's files

| Option | How it works | Verdict |
|---|---|---|
| `/tmp` only | ChromaDB writes to Lambda's temporary disk | ❌ Facts lost when the worker stops |
| S3 copy | Download files at start of each call, upload at end | ⚠️ Cheap, but slow as data grows and loses facts when two users save at once |
| **EFS** | ChromaDB reads and writes directly on a shared network disk | ✅ Chosen |
| Your laptop | Run ChromaDB locally | ❌ Lambda can't reach it, laptop must stay on, and fails "cdk deploy whole stack" |
| Always-on server (EC2/ECS) | ChromaDB runs 24/7 on its own server | ⚠️ Works, but about $50 a month with the networking needed |

### Cost comparison for the demo (approximate, us-east-1)

| Option | Extra cost per month |
|---|---|
| S3 copy | ~$0.01 |
| EFS + NAT Gateway | ~$33 |
| EFS + VPC endpoints (Bedrock, SES) | ~$15 |
| **EFS + split Lambdas (chosen)** | **~$0.01** |

Shared costs for any option: Bedrock (Claude) about $3–5 for the demo. Lambda, API Gateway, DynamoDB, EventBridge, and SES are mostly free tier.

---

## 4. The design we tested: split Lambdas

```
  Main Lambda (zip, OUTSIDE the VPC) ──► Bedrock (Claude), DynamoDB, SES
        │
        │ invokes
        ▼
  ┌──── VPC (private, no internet, free) ─────────────────────┐
  │  Memory Lambda (container image) ──reads/writes──► EFS    │
  │  ChromaDB runs here                     facts live here   │
  └───────────────────────────────────────────────────────────┘
```

- **Memory Lambda:** inside the VPC, talks only to EFS, so no internet and no NAT is needed.
- **Main Lambda:** outside the VPC, reaches Bedrock and SES normally.
- The AI model is **packed into the container at build time**, because the VPC has no internet.

**Analogy:** the container is a tiffin box (the tools), and EFS is a locker (the notebook of facts). Every new worker gets a fresh tiffin box but opens the same locker.

---

## 5. Sprint 1: Do facts survive a Lambda restart?

| | Plan | Result |
|---|---|---|
| **Hypothesis** | ChromaDB on EFS keeps facts between separate Lambda calls | ✅ True |
| **Success signal** | Save a fact, restart all workers, recall it in under 2 s | ⚠️ Partly. Fact found. Cold recall 3.7 s, warm 0.7 s. |
| **Kill criteria** | Fact lost, slow even when warm, or costs over $20/month | ✅ None hit |
| **Timebox** | 1 h, extended to 3 h | About 2 h |

**Test steps and results**

| Step | Result |
|---|---|
| Save "Ravi moved to Mumbai" | Saved (49 s, one-time first start) |
| Force all workers to shut down | Simulates "next day" |
| Recall "Where is Ravi?" with a new worker | ✅ Found, 3.7 s |
| Recall again (warm) | ✅ Found, 0.7 s |
| Recall for a user with no facts | ✅ "no record yet" |

**Verdict: PARTIAL.** Persistence works. Only the cold-start speed missed the 2 s target.

---

## 6. Sprint 2: What happens with many users at once?

| | Plan | Result |
|---|---|---|
| **Hypothesis** | 5 users can save and recall at the same time without errors or lost facts | ❌ False with default settings. ✅ True with one copy at a time. |
| **Riskiest assumption** | Many copies can write to the same ChromaDB file on EFS | ❌ Wrong |
| **Timebox** | 1.5 h | About 1 h |

### Run A: default settings (AWS starts as many copies as needed)

| Test | Result |
|---|---|
| 5 users save 15 facts at once | ❌ **0 saved.** All timed out at 60 s. |
| 10 users save 30 facts at once | ❌ **0 saved** |
| Recall | ❌ "database is locked" errors |

**Why:** ChromaDB stores facts in one SQLite file. Only one writer can use it at a time, and locking on a network disk (EFS) is slow. 15 copies creating the file together blocked each other. Copies that hit an error stayed broken afterwards.

**Analogy:** 15 customers rushing one billing counter at once. Nobody gets billed.

### Run B: follow-up tests

| Test | Saved | Missing | Leaked to wrong user | Slowest save |
|---|---|---|---|---|
| Create the DB with one save first, then 5 users at once | 15/15 ✅ | 0 | 0 | 26.7 s |
| **One copy only**, 5 users | 15/15 ✅ | 0 | 0 | 30.3 s |
| **One copy only**, 10 users | 30/30 ✅ | 0 | 0 | 37.5 s |

With one copy, extra requests are rejected with "too many requests". The caller waits and retries. In the 10-user test there were 149 retries, and every fact was still saved.

**Analogy:** a guard lets one customer to the counter at a time. Slower, but nobody's bill is lost.

**Verdict: PIVOT.** The default design is broken. The one-copy design works.

---

## 7. How the three memories behave with many users (e.g. 6 at once)

| Memory | Where it lives | Many users at once |
|---|---|---|
| **Short-term** (current chat) | Inside each request in the main Lambda | ✅ No waiting, nothing shared |
| **Long-term** (facts) | ChromaDB via the memory Lambda (1 copy) | ✅ Correct, but users take turns. With 6 users, the last waits about 6–12 s extra. |
| **Episodic** (past outcomes) and tasks | DynamoDB | ✅ No waiting |

---

## 8. Design options going forward

| Option | Idea | Cost | Speed with many users | Effort | Spec fit | Tested |
|---|---|---|---|---|---|---|
| **A. One copy** (recommended) | Memory Lambda limited to 1 copy; callers retry | ~$0 | OK | Low | ✅ | ✅ |
| **B. A + queue** | Saves go into an SQS queue and are processed in the background | ~$0 | Better | Medium | ✅ | ❌ |
| **C. Chroma server** | ChromaDB on an always-on ECS/EC2 server | ~$50/mo | Best | High | ✅ | ❌ |
| **D. AWS vector store** | Replace ChromaDB with an AWS service | Low | Best | Medium | ❌ spec says ChromaDB | ❌ |

**Recommendation: Option A.** It is free, tested, matches the spec, and handles the demo and the 5-user stretch test. The queue from Option B can be added later if replies feel slow.

---

## 9. Rules to carry into Define and Build

**Design rules**
1. Memory Lambda: container image, inside an isolated VPC, ChromaDB on EFS at `/mnt/chroma`.
2. Main Lambda: zip, outside the VPC. **No NAT Gateway.**
3. Memory Lambda **reserved concurrency = 1** (one copy only).
4. Main Lambda **retries** "too many requests", waiting a little longer each time (exponential backoff with jitter).
5. Memory Lambda **reconnects to ChromaDB** after any error.
6. **Create the ChromaDB collection once** before real users arrive.
7. Every fact is saved with a `saved_at` timestamp, and recall sorts newest first. This is the basis for the "fresher fact wins" rule.
8. The AI embedding model is packed into the container image, because the VPC has no internet.

**Limits to respect**
- API Gateway waits at most **30 seconds** for a reply. Keep memory calls to 1–2 per user message.
- Cold recall is about 3.7 s. Accept it for the demo, or add an EventBridge "keep-warm" ping.
- Deploys are slow (1.7 GB image), so keep the memory Lambda code stable.

**Build to-do**
- Re-run a **5-user test** against the real, fully built assistant.

**Open questions**
- Choose option A, B, C, or D.
- Should `recall_episodes` use DynamoDB or ChromaDB? (The spec allows either.)
- Keep-warm ping, or accept the slow cold start?

---

## 10. Setup notes

- **AWS profile:** use `infinitra-build` (SSO, admin role, shared team account `build-team-b`). Name all resources with the prefix `siva-cos` and tag them `project=siva-cos`.
- **Credentials issue:** `~/.aws/credentials` has an old `[infinitra-build]` entry with stale keys. CDK reads it and fails. Delete that block, or run this before CDK commands:
  ```
  eval "$(aws configure export-credentials --profile infinitra-build --format env)"
  ```
- **Docker Desktop** must be running for `cdk deploy` (it builds the container image).
- The first image upload can time out on a slow connection. Retrying continues from where it stopped.

---

## 11. Files created during Explore

| Path | Purpose |
|---|---|
| `spike/efs-chroma/app.py`, `stack.py`, `cdk.json` | CDK test stack (VPC, EFS, memory Lambda), locked to account 705229834629 |
| `spike/efs-chroma/lambda/` | `Dockerfile`, `handler.py` (save / recall / count), `embedding.py` |
| `spike/efs-chroma/test_persistence.py` | Sprint 1 test: save → restart → recall |
| `spike/efs-chroma/test_concurrency.py` | Sprint 2 test: 5 and 10 users at once (default settings) |
| `spike/efs-chroma/test_followup.py` | Sprint 2 follow-ups: warm-up first, and one copy only |
| `docs/explorations/001-…`, `002-…` | Detailed sprint records |
| `.compass/state.json`, `context.json`, `config.yml` | Compass project state and decisions |

**AWS resources:** all test stacks were deleted (`cdk destroy`). Nothing is running. One leftover is the container image in CDK's shared ECR storage, which costs about $0.07 a month.

---

## 12. Next step

Pick a storage design (**A** recommended), then move to **Define**: write down the requirements, limits, and risks from the spec together with these findings.
