# Backlog: production recovery

Everything here is **blocked on Cloud SQL permissions**, not on code. The code side shipped in
`feat/migration-safety` (PR #21); these are the cloud steps nobody on the team can currently run except the
project owner.

## Why it is blocked

`ac215-project-509923` has one owner, `ritatafan888@gmail.com`. Other team accounts hold `roles/viewer`
plus `run.admin`, `artifactregistry.editor` and `iam.serviceAccountUser` — enough to read the project and
deploy Cloud Run, but **not** enough for `cloudsql.backupRuns.create` or `cloudsql.instances.update`.

Unblock either way:

* the owner runs the steps below, or
* the owner grants `roles/cloudsql.admin` (and `roles/serviceusage.serviceUsageConsumer`, which is also
  missing — without it `gcloud monitoring uptime list-configs` fails) to whoever will.

## Current production state

| | |
|---|---|
| Deployed image | `api/rag/frontend : 35e46c1` — **4 commits behind** `milestone3` |
| Database | `001` + `002` applied, **`003_multi_caregiver.sql` missing** |
| Symptom | `/health` 200, `/docs` 200, `/api/conditions` 200; **every database route 500** with `column "is_persona" does not exist` |
| Cloud SQL backups | **none**, and automated backups are off |
| Cloud Run jobs | `bp-kb-load` only — `betterpaws-seed` was never created, which is the root cause |

The deploy used `deploy_cloudrun.sh all`, which is `build chroma rag kb api frontend urls smoke` — `seed`
(the only thing that applied schema at the time) is in `first`, not `all`. A schema-changing release shipped
with the schema step omitted by definition.

## Pending work, in order

- [ ] **1. Back up Cloud SQL** *(owner)* — on-demand backup, record the ID, confirm `SUCCESSFUL`.
      There is no recovery point today, so nothing below should happen first.
      Commands: [DEPLOY.md → Back up first](../DEPLOY.md#back-up-first-project-owner-only)
- [ ] **2. Enable automated backups** *(owner)* — daily, 7 retained. PITR is optional and **restarts the
      instance**, so schedule it separately.
- [ ] **3. Inspect the database (read-only)** — run `app.scripts.db_inspect` as a Cloud Run job and read
      `Rows it would delete: N`. Migration 003 is additive except one
      `DELETE FROM group_members WHERE user_id IS NULL`. On the seeded baseline N = 0 (verified on a
      replica: `group_members` 8 → 8), but production may hold rows added by real users joining groups.
      Those are the only rows at risk.
      Procedure: [DEPLOY.md → Inspect before migrating](../DEPLOY.md#inspect-before-migrating-read-only)
- [ ] **4. Apply migration 003** — `deploy_cloudrun.sh migrate_check` then `migrate`. Schema only; no demo
      data, no visit reports, no Cloud Storage writes. Do **not** use the seed job for this.
- [ ] **5. Verify** — `/health/ready` → 200 `{"schema":"current"}` and `/api/me` → 200 (currently 500).
- [ ] **6. Deploy `milestone3` HEAD** — `deploy_cloudrun.sh build` then `all`. `all` now ends in
      `ready_gate` and a smoke test that fails on any non-2xx, so a repeat of this outage stops the deploy.
- [ ] **7. Live API verification** — the 16 integration tests against the deployment:
      `API_URL=$(gcloud run services describe bp-api --region us-central1 --format='value(status.url)')
      uv run pytest tests/integration/test_live_api.py -v` from `src/api-service`.
      Eight of them are new and cover the database-backed routes that had no live coverage.
- [ ] **8. Re-run `setup_monitoring.py`** — adds the third uptime check on `/health/ready` and the
      "database or schema unavailable" alert. It will fail immediately against today's production, which is
      correct, and go green after step 4.

## Decide separately

- [ ] Seeding demo data (`deploy_cloudrun.sh seed`) is **not** needed to fix the outage. It writes a visit
      report row and PDF on every run even when it skips the replay, so run it only when you actually want
      the demo household refreshed.
- [ ] `tests/integration/test_live_api.py` still does not run in CI — it needs a deployment to point at.
      Consider a post-deploy CI job once deployment is automated.
