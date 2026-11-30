# Explore experiment scripts

The three scripts that produced the numbers in `../001-chromadb-on-efs-lambda.md` and `../002-chromadb-efs-concurrent-users.md`.

| Script | Question it answered | Result |
|---|---|---|
| `test_persistence.py` | Does a fact saved in ChromaDB on EFS survive a Lambda cold start? | Yes. Cold recall 3.7 s, warm 0.7 s, "no record yet" for an empty user |
| `test_concurrency.py` | What happens when 5, then 10 users save at the same moment (default Lambda scaling)? | 0 of 15 and 0 of 30 saved: "database is locked", timeouts |
| `test_followup.py` | Does it work after a warm-up save, and with only one Lambda copy at a time? | Warm-up first: 15/15. One copy: 15/15 (5 users) and 30/30 (10 users), 0 missing, 0 leaked |

## These scripts need a stack that no longer exists
They call a Lambda named `siva-cos-spike-memory`, which belonged to a temporary test stack (`SivaCosSpikeEfsChroma`) that was deleted after Explore. They are kept as **evidence of how the numbers were produced**, not as something to run against the final system.

To rerun them, restore the experiment's CDK code from git history, deploy it, run the scripts, then destroy it:

```bash
git checkout 3242c2e -- spike            # restores spike/efs-chroma (CDK stack + Lambda code)
cd spike/efs-chroma
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # cdk.json runs .venv/bin/python
cdk deploy SivaCosSpikeEfsChroma         # needs Docker + AWS login for account 705229834629
.venv/bin/python ../../docs/explorations/scripts/test_persistence.py   # then test_concurrency.py, test_followup.py
cdk destroy SivaCosSpikeEfsChroma
```

The final system's own tests are in `tests/` (see the main README).
