# Production status and backlog

Verified on 2026-11-13. Deployment configuration and commands:
[DEPLOY.md](../DEPLOY.md#production-state-last-verified-2026-11-13).

## Current production state

| Component | Status |
|---|---|
| Deployed images | API `b79f1c2`; RAG and ChromaDB `6a1bbcb`; frontend `4f4001b` |
| Database | Migrations `001`–`004` applied and recorded in `schema_migrations` |
| Readiness | `/health/ready` returns 200 with `schema: current`; checks Cloud SQL and migrations |
| Cloud SQL backups | On-demand backup `1794536373797`; daily automated backups at 08:00 UTC, 7 retained |
| Cloud Run jobs | `bp-kb-load` (manual reload), `betterpaws-seed`, `betterpaws-migrate`, `betterpaws-migrate-check` |
| Knowledge base | 32 documents, 223 chunks, snapshot `kb-3f6ea74b4d7f`; live ids, texts and metadata match the repository |
| Instance startup | Knowledge base built into the ChromaDB image; two isolated fresh containers each passed count, snapshot and vector-query checks |
| Monitoring | 6 log-based metrics, 3 uptime checks (including `/health/ready`), 6 enabled alerts and the production dashboard |
| Live API tests | 17/17 passed |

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
