# Production status and backlog

Production moved to GKE in Milestone 5 and is deployed by CD from `main`: see
[DEPLOY_K8S.md](../DEPLOY_K8S.md#production-state-2026-12-13). The state below is the Milestone 4 Cloud Run
deployment, which still runs as a fallback, verified on 2026-12-03 (configuration and commands:
[DEPLOY.md](../DEPLOY.md#production-state-last-verified-2026-12-03)). Since then Cloud Run's api and frontend
were updated (api `ea161b9`, frontend `b4c296d`) and migrations `005`-`006` applied.

## Current production state

| Component | Status |
|---|---|
| Deployed images | API, RAG and frontend `63eaf67`; ChromaDB `6a1bbcb`, unchanged. The `milestone4` branch has moved on since, so the branch tip is **not** what is deployed |
| Merged after the deployment, not live | Ask conversation history and its migration `006_conversations.sql` (`67d3ee1`), the tab-restore and conversation-switch fixes, documentation. Deploying these would need `006` applied to production first |
| Scope classifier | Runs in process inside `bp-rag`: artifact `model:b650f055-7d6c7e42`, `mode=hybrid`, `required=true`, `degraded=false`. No separate service, no Vertex endpoint, no added standing cost |
| Database | Migrations `001`–`004` applied and recorded in `schema_migrations` |
| Readiness | `/health/ready` returns 200 with `schema: current`; checks Cloud SQL and migrations |
| Cloud SQL backups | On-demand backup `1794536373797`; daily automated backups at 08:00 UTC, 7 retained |
| Cloud Run jobs | `bp-kb-load` (manual reload), `betterpaws-seed`, `betterpaws-migrate`, `betterpaws-migrate-check` |
| Knowledge base | 32 documents, 223 chunks, snapshot `kb-3f6ea74b4d7f`; live ids, texts and metadata match the repository |
| Instance startup | Knowledge base built into the ChromaDB image; two isolated fresh containers each passed count, snapshot and vector-query checks |
| Monitoring | 6 log-based metrics, 3 uptime checks (including `/health/ready`), 6 enabled alerts and the production dashboard |
| Live API tests | 17/17 passed |
| Live classifier checks | 4/4 as designed, including a refusal (`treatment_change`) that the regex rules do not produce |

Monitoring resources are verified through the Cloud APIs. Running `setup_monitoring.py` requires Python 3.9+
and an account with the necessary monitoring and service-usage permissions.

## Verification commands

From the repository root:

```bash
python tools/check_live_kb.py
bash src/deployment/deploy_cloudrun.sh smoke
```

For the live API tests:

```bash
cd src/api-service
API_URL=https://bp-api-6yhcjibbna-uc.a.run.app uv run pytest tests/integration/test_live_api.py -v
```

## Milestone 5 backlog

- [ ] **Give ChromaDB persistent storage.** The collection is baked into the `chroma` image, so a rebuilt
      or replaced instance starts from whatever that image holds and any later knowledge-base change is
      lost. A mounted volume or GCS-backed store would keep the index independent of the image.
- [ ] **Automate knowledge-base recovery.** `bp-kb-load` is a manual job today. Recovery should be a single
      documented command, or triggered automatically when a fresh instance reports an empty or stale
      collection, with `tools/check_live_kb.py` as the gate.
- [ ] **Optimise standing infrastructure cost.** Cloud SQL `db-f1-micro` and `bp-chromadb` run continuously
      and account for most of the monthly spend. Options worth measuring: scaling Cloud SQL to zero outside
      demo windows, `min-instances=0` where latency allows, and sharing one ChromaDB instance across
      environments.

These three are deferred deliberately. Changing them now would mean recreating or migrating running
infrastructure, which the Milestone 4 deployment set out not to do.

## Settled

- [x] **Clarification versus confirmation semantics.** Answering a `clarify` item (a reply with `reply_to`)
      already saves the note as a confirmed record; it is not filed under Uncertainty. The PR #36 failures came
      from the tests, not the API (see [TESTING.md](TESTING.md#collaborative-caregiving-tests)), and an
      answered clarification now has its own browser test.

## Remaining improvements

- [ ] **Enable point-in-time recovery if needed.** PITR restarts the Cloud SQL instance, so schedule it
      separately. Daily automated backups are enabled.
- [ ] **Run live API tests after deployment in CI.** The 17 tests require `API_URL` and a running deployment;
      they currently run manually.
- [ ] **Narrow Docker build contexts.** The training image needs the dataset checks under `tools/`;
      per-image ignore files would keep unrelated files out of the other build contexts.
- [ ] **Distinguish missing resources from permission errors during cleanup.** The cleanup commands use
      `|| true`, so a permission failure can look like a successful teardown.
- [ ] **Use a team W&B entity if desired.** The linked runs are under
      `xutx-lavinia2003-harvard-university`; moving them requires updating the documentation links.
- [ ] **Limit migration-job environment variables.** `migrate` and `migrate_check` receive the full
      `api_env()`, including sign-in settings they do not use.

Run `deploy_cloudrun.sh seed` when demo data needs refreshing. It writes a report row and PDF on every run,
even when it skips replaying notes.
