# Exploration: ChromaDB on EFS behind Lambda

> **Note:** the experiment's test scripts are in `docs/explorations/scripts/`. The rest of the experiment code (`spike/efs-chroma/`: CDK stack and Lambda) was removed from the tree after Explore and is preserved in git history: `git show 3242c2e:spike/efs-chroma/<file>`, or `git checkout 3242c2e -- spike` to restore it.

## Hypothesis Card

| | Predicted | Actual |
|---|---|---|
| **Hypothesis** | We believe ChromaDB can run in AWS and keep long-term facts between separate Lambda calls. Refined: ChromaDB on EFS, in a VPC memory Lambda (container image), keeps facts across cold starts at ~$0 extra. | Holds. Fact saved in one worker was recalled by a brand-new worker after all workers were discarded. |
| **Success signal** | Save a fact; after the worker shuts down, recall it in a separate call; correct fact in under 2 s. | Partly met. Correct fact returned. Cold recall 3.7 s (miss); warm recall 0.7 s (hit). |
| **Kill criteria** | Fact lost even with EFS/S3; OR recall consistently over 2 s even when warm; OR always-on server over ~$20/month. | None hit. No data loss, warm recall 0.7 s, no NAT/endpoints/servers (~$0 extra). |
| **Riskiest assumption** | ChromaDB files can be kept safely on EFS or S3, so facts survive worker shutdown. | Correct for EFS. S3 not tested. |
| **Timebox** | 1 h, extended to 3 h | About 2 h. First hour on concepts, rest on deploy and test. |

**Verdict**: PARTIAL. The core risk (persistence) is validated and no kill criterion was hit. Only the cold-start latency target was missed.

## What Was Built

`spike/efs-chroma/` (CDK Python, stack `SivaCosSpikeEfsChroma`, account 705229834629, us-east-1):
- VPC with 2 private isolated subnets. No NAT Gateway, internet gateway, or VPC endpoints.
- EFS file system (encrypted) with an access point mounted at `/mnt/chroma`.
- Memory Lambda `siva-cos-spike-memory`: container image, arm64, 2048 MB, ChromaDB 1.x, ops `save` / `recall` / `count`.
- `test_persistence.py`: save → force cold start (env var change) → recall → warm recall → empty-user recall.

## Evidence

Test run on 2026-11-29 (test user `spike-377584`):

| Step | Cold? | Wall time | Result |
|---|---|---|---|
| save "Ravi moved to Mumbai" | yes (first ever) | 49.3 s | saved with `saved_at` timestamp |
| recall "Where is Ravi?" after forced cold start | yes | 3.7 s | "Ravi moved to Mumbai", same timestamp |
| recall again | no | 0.7 s | same fact |
| recall for user with no facts | no | 0.6 s | `"note": "no record yet"` |

Cold-start breakdown: about 1.2 s importing ChromaDB, 0.5 s handler, the rest is AWS starting the container.

## What Worked

- EFS persistence across cold starts, with no S3 copy step.
- An isolated VPC with no internet works, because the ONNX embedding model is baked into the image and Chroma telemetry is off.
- Semantic recall matched "Where is Ravi?" to "Ravi moved to Mumbai" (distance 0.26).
- Per-user filtering (`where={"user_id": ...}`) and "no record yet" on a miss.
- Pinning `env.account` in `app.py` as a deploy-target safety lock.

## What Didn't Work

- Cold recall misses the 2 s target (3.7 s).
- The first ECR push timed out on a large layer. A retry worked.
- CDK ignored the SSO login because of a stale `[infinitra-build]` entry in `~/.aws/credentials`. Workaround: `eval "$(aws configure export-credentials --profile infinitra-build --format env)"`.

## Surprises

- The image is 1.72 GB (ChromaDB deps 475 MB, model 175 MB), and the deploy took about 27 min, mostly upload time.
- The very first invocation took 49 s (one-time image load and DB creation).
- CDK printed "failed" after the stack reached `CREATE_COMPLETE`, because a request signature expired during the long wait.

## Carry Forward

**Validated patterns** (treat as constraints in Define):
- Split Lambdas: the memory Lambda sits in an isolated VPC with EFS, and the main Lambda stays outside the VPC and invokes it. No NAT is needed.
- Memory Lambda is packaged as a container image (ChromaDB is too big for a zip).
- Facts carry a `saved_at` ISO timestamp in metadata. Recall sorts newest first, the basis for the fresher-fact rule.

**Discovered constraints**:
- Cold recall is about 3.7 s. Plan a keep-warm EventBridge ping, or accept it for the demo.
- The VPC Lambda has no internet, so everything it needs must be in the image.
- Deploys are slow (large image). Keep the memory Lambda code stable and iterate on the main Lambda.

**Risks identified**:
- ChromaDB uses SQLite. Concurrent writes from several workers on EFS (NFS) may lock or corrupt. Untested. Relevant to the stretch "load depth" item (5+ users). One possible fix is reserved concurrency of 1 on the memory Lambda.
- The account is a shared team account, so keep the `siva-cos` prefix and tags on everything.

**Open questions**:
- Keep-warm ping, or accept the cold start?
- Is concurrent write safety on EFS good enough for 5 parallel users?
- Should `recall_episodes` use DynamoDB or ChromaDB? (The spec allows either.)

## Decision

Graduate, carrying the cold-start constraint and the concurrency risk into Define. The core risk (persistence) is resolved. The latency miss has cheap mitigations, and the concurrency question can be tested during Build.

Next: tear down the spike stack (`cdk destroy`), then start Define.
