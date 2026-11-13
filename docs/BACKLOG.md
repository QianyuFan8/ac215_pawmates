# Backlog: production recovery

> **Recovery completed 2026-11-13.** Steps 1-7 below are done: backup `1794536373797`, automated backups on,
> 003 and 004 applied and recorded, `milestone3` (`b79f1c2`) deployed, `/health/ready` 200 `schema: current`,
> 17/17 live API tests passing. Details in [DEPLOY.md → Production state](../DEPLOY.md#production-state-last-verified-2026-11-13).
> **Step 8 (monitoring) is still blocked** — see below.

The code side shipped in `feat/migration-safety` (PR #21); the cloud steps needed the project owner's
permissions.

## Why it is blocked

`ac215-project-509923` has one owner, `ritatafan888@gmail.com`. Other team accounts hold `roles/viewer`
plus `run.admin`, `artifactregistry.editor` and `iam.serviceAccountUser` — enough to read the project and
deploy Cloud Run, but **not** enough for `cloudsql.backupRuns.create` or `cloudsql.instances.update`.

Unblock either way:

* the owner runs the steps below, or
* the owner grants `roles/cloudsql.admin` (and `roles/serviceusage.serviceUsageConsumer`, which is also
  missing — without it `gcloud monitoring uptime list-configs` fails) to whoever will.

**`roles/cloudsql.admin` has since been granted**, which unblocked steps 1-7.
**`roles/serviceusage.serviceUsageConsumer` has not**, which is the only thing still blocking step 8.

## Current production state

| | |
|---|---|
| Deployed image | `api : b79f1c2` (milestone3 HEAD) — *was* `35e46c1`, 4 commits behind |
| Database | `001`-`004` applied **and recorded** in `schema_migrations`, which did not exist before |
| Symptom | resolved — `/health/ready` 200 `schema: current`, every database route 200 |
| Cloud SQL backups | `1794536373797` on demand, plus daily automated at 08:00 UTC, 7 retained |
| Cloud Run jobs | `bp-kb-load`, `betterpaws-seed`, `betterpaws-migrate`, `betterpaws-migrate-check` |

The deploy used `deploy_cloudrun.sh all`, which is `build chroma rag kb api frontend urls smoke` — `seed`
(the only thing that applied schema at the time) is in `first`, not `all`. A schema-changing release shipped
with the schema step omitted by definition.

## Pending work, in order

- [x] **1. Back up Cloud SQL** **DONE** — `1794536373797`, SUCCESSFUL. *(owner)* — on-demand backup, record the ID, confirm `SUCCESSFUL`.
      There is no recovery point today, so nothing below should happen first.
      Commands: [DEPLOY.md → Back up first](../DEPLOY.md#back-up-first-project-owner-only)
- [x] **2. Enable automated backups** **DONE** — daily 08:00 UTC, 7 retained, no restart. PITR still pending. *(owner)* — daily, 7 retained. PITR is optional and **restarts the
      instance**, so schedule it separately.
- [x] **3. Inspect the database (read-only)** **DONE** — 0 rows at risk; `group_members.user_id` already existed, so the DELETE is guarded out. — run `app.scripts.db_inspect` as a Cloud Run job and read
      `Rows it would delete: N`. Migration 003 is additive except one
      `DELETE FROM group_members WHERE user_id IS NULL`. On the seeded baseline N = 0 (verified on a
      replica: `group_members` 8 → 8), but production may hold rows added by real users joining groups.
      Those are the only rows at risk.
      Procedure: [DEPLOY.md → Inspect before migrating](../DEPLOY.md#inspect-before-migrating-read-only)
- [x] **4. Apply migration 003** **DONE** — 003 and 004 both applied and recorded; row counts unchanged. — `deploy_cloudrun.sh migrate_check` then `migrate`. Schema only; no demo
      data, no visit reports, no Cloud Storage writes. Do **not** use the seed job for this.
- [x] **5. Verify** **DONE** — `/health/ready` 200 `schema: current`. — `/health/ready` → 200 `{"schema":"current"}` and `/api/me` → 200 (currently 500).
- [x] **6. Deploy `milestone3` HEAD** **DONE** for `bp-api` (`b79f1c2`). — `deploy_cloudrun.sh build` then `all`. `all` now ends in
      `ready_gate` and a smoke test that fails on any non-2xx, so a repeat of this outage stops the deploy.
- [x] **7. Live API verification** **DONE** — 17/17 pass. — the 16 integration tests against the deployment:
      `API_URL=$(gcloud run services describe bp-api --region us-central1 --format='value(status.url)')
      uv run pytest tests/integration/test_live_api.py -v` from `src/api-service`.
      Eight of them are new and cover the database-backed routes that had no live coverage.
- [ ] **8. Re-run `setup_monitoring.py`** *(blocked — needs the owner)* — adds the third uptime check on
      `/health/ready` and the "database or schema unavailable" alert. **Attempted 2026-11-13 and refused**
      with `PERMISSION_DENIED: Grant the caller the roles/serviceusage.serviceUsageConsumer role`. It fails
      on its first API call, so nothing partial was created. Run it with Python 3.9+ — it uses
      `str.removeprefix`, and macOS `/usr/bin/python3` is 3.8.

## Decide separately

- [ ] Seeding demo data (`deploy_cloudrun.sh seed`) is **not** needed to fix the outage. It writes a visit
      report row and PDF on every run even when it skips the replay, so run it only when you actually want
      the demo household refreshed.
- [ ] `tests/integration/test_live_api.py` still does not run in CI — it needs a deployment to point at.
      Consider a post-deploy CI job once deployment is automated.

---

# Noncritical, found by the integration review

From [MERGE_READINESS.md](MERGE_READINESS.md). None of these blocks the merge of #21, #22, #23 or #26.

- [ ] **`.dockerignore` no longer excludes `tools/`.** #23 removed that exclusion so the training image can
      carry `tools/scope_build.py` and `tools/scope_validate.py`. The build context is the repo root for
      every image, so `tools/` now also lands in the api, rag, data-processor and frontend contexts. Harmless
      but it makes four images slightly larger than they need to be; a per-image `.dockerignore`, or copying
      the two files into the training image some other way, would undo it.
- [ ] **`cleanup` still reports success when a delete fails.** Its `|| true` is deliberate — the resources
      may not exist — but it means a genuine permission error during teardown looks like a clean cleanup.
      Distinguishing "not found" from "denied" would make it honest.
- [ ] **The W&B URLs embed a personal entity name.** `FINAL_EVALUATION.md` and `RESULTS.md` link
      `xutx-lavinia2003-harvard-university`. That is what makes the links resolve; moving the two runs to a
      team entity and re-linking would keep an individual's account name out of the repository.
- [ ] **`migrate` and `migrate_check` receive `api_env()` in full**, including `AUTH_MODE` and
      `GOOGLE_CLIENT_ID`, which those jobs do not use. Harmless today because `app.scripts.migrate` does not
      import the sign-in config; a narrower env for the migration jobs would keep it that way on purpose
      rather than by luck.
- [ ] **`test_live_api.py` is 17 tests that never run in CI.** They need `API_URL` and are skipped
      everywhere except a manual run against a deployment. Worth either wiring into a post-deploy step or
      marking clearly as manual, so the skip count stops looking like coverage.

