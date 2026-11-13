# Milestone 3 integration review: PR #21, #22, #23, #26

All four merged together on `integration/milestone3-review`, every suite run against the combined tree, and
two P1 defects fixed. **Verdict: safe to merge, in the order below, after `migrate` is run against Cloud
SQL.** Nothing was deployed and no cloud resource was changed.

> **Status.** #22, #23 and #26 have since been squash-merged into `milestone3`; #21 was resolved against the
> new base and carries the deploy fail-fast fix, because that defect originates in #21. The Vertex pipeline
> state fix is this PR. The merge order below is kept as the record of how they were sequenced.

## What was combined

`origin/milestone3` moved during this work — **#25 (Sign in with Google) and #27 (legal pages) landed**, and
#25 touched `deploy_cloudrun.sh` and `app/main.py`, which is where the conflicts come from.

| PR | branch | base | GitHub says | merge base |
|---|---|---|---|---|
| #21 | `feat/migration-safety` | `milestone3` | **CONFLICTING / DIRTY** | `977c22d` |
| #22 | `feat/scope-classifier` | `milestone3` | MERGEABLE / CLEAN | `977c22d` |
| #23 | `feat/scope-pipeline` | **`feat/scope-classifier`** | MERGEABLE / CLEAN | `977c22d` |
| #26 | `eval/caregiver-agent` | `milestone3` | MERGEABLE / CLEAN | `dc1ab20` |

#23 branched from `966c5bd`, which is **three commits behind** the current tip of #22 (the final evaluation,
the dietary note and the W&B work landed on #22 afterwards). Git handles that, but #23 must be merged after
#22 and retargeted, not before.

## Conflicts, and how they were resolved

Three, all from #21 against the sign-in work that landed while it was open.

**`src/api-service/app/main.py`** — both branches added imports. Union: `schema` and `pool` (#21's readiness
gate) alongside `signin` (#25). `startup()` now calls both `signin.check_config()` and
`storage.ensure_buckets()`.

**`src/deployment/deploy_cloudrun.sh`, usage block** — #21 documents `migrate`, `migrate_check` and
`ready_gate`; `milestone3` has the newer seed description (four cases, from #24). Both kept.

**`src/deployment/deploy_cloudrun.sh`, `smoke()`** — the substantive one. #21 rewrote the smoke test to
**fail on any non-2xx**; #25 made `/api/me` require authentication. Taking either side alone is wrong:

* #21's version alone asserts `GET /api/me` → 200, which **fails against a correctly working deployment**
  once `AUTH_MODE=google`.
* #25's version alone prints responses and never fails, which is the defect #21 existed to fix.

Resolved as: assert `401` on `/api/me` unauthenticated, sign in through `/api/auth/demo` into a cookie jar,
then assert `200` with the cookie — keeping #21's fail-on-non-2xx and #25's auth flow. `/api/auth/config` is
checked too.

**`.github/workflows/ci.yml`** — both branches appended to the end of the file: #21 a whole `db-tests` job,
#23 a pipeline-compile step belonging to the `test` job. The step went inside `test`, the job after it. Both
present and the YAML parses.

## P1 defects found and fixed

### 1. `run --wait` exited 1 on every pipeline that succeeded (`d4de5e6`)

`pipeline.py` ended with `return 0 if "SUCCEEDED" in str(job.state) else 1`. `PipelineState` is an
`IntEnum`, and **Python 3.11 changed `IntEnum.__str__` to `int.__str__`**, so:

```
str(PipelineState.PIPELINE_STATE_SUCCEEDED)            == '4'
"SUCCEEDED" in str(PipelineState.PIPELINE_STATE_SUCCEEDED) -> False
```

Reproduced against the installed SDK. The evidence was already in the committed log of the real run —
`final state: 4` is where that line should have printed `SUCCEEDED`. `do_status` had the same bug more
quietly: it stripped the prefix `PipelineState.PIPELINE_STATE_` from a string that is a bare number, and
printed the number.

Fixed by reading `.name`, which is stable across the pre- and post-3.11 behaviour and across
`aiplatform_v1` / `v1beta1`, with a fallback that re-looks-up a bare int. A state outside the terminal set
— `wait()` returning while the run is still going — is reported as unfinished and still exits non-zero.
**19 tests**, over the real enum members: SUCCEEDED → 0; FAILED, CANCELLED, CANCELLING, RUNNING, PENDING,
QUEUED, PAUSED → non-zero; and one asserting the SDK really does stringify to a number, so that if the
platform changes the fix is known to be redundant rather than silently wrong.

**The real Vertex run was not re-run.** Its committed artifacts are unchanged and still verify (below).

### 2. A failed `docker build` pushed an image and exited 0

**Introduced by #21 itself.** Commit `65401ce` changed the dispatcher from `do "$s"; done` to
`do "$s" || { echo "STEP FAILED: $s"; exit 1; }` in order to name the failing step. `milestone3` does not
have the bug, because a plain call keeps errexit live. The fix therefore belongs in #21, and is committed
there (`73387af`) rather than in a follow-up — merging #21 without it would introduce the defect.

`deploy_cloudrun.sh` dispatched steps as `"$s" || { echo "STEP FAILED: $s"; exit 1; }`. A shell function
called as the left side of `||` runs **with errexit disabled for its whole body**, so that line reads as
fail-fast and is the opposite. Reproduced with stub `docker`/`gcloud` on `PATH`, failing only the api build:

```
docker build ... -f src/api-service/Dockerfile ...   -> exit 1
docker push  .../api:testtag                         <- ran anyway
docker build/push rag, data-processor, frontend      <- all ran
deploy_cloudrun.sh build exit code: 0
```

So a failed build was followed by a push of whatever already carried that tag, the other three images went
up, and `deploy_cloudrun.sh all` would have deployed a stale api image and reported success.

The fix is the dispatcher rather than each command: a plain `"$s"` keeps errexit live inside the step, so the
first failing command stops everything — build, push, migration and deploy alike. The `ERR` trap only names
the step on the way out, and needs `set -E` to be inherited by the step functions. After the fix the same
reproduction stops at the failed build, pushes nothing, and exits 1. `cleanup`'s `read` now tolerates a
closed stdin, which errexit would otherwise turn into an abort instead of "cancelled".

**8 tests** driving the real script with stubs: no push after a failed build, no later images, no later
steps, a failed push stops the rest, the step is named, a clean run still builds and pushes all four, the
step names are unchanged, and a guard on the `"$s" ||` shape itself.

## Test results on the combined tree

| suite | result |
|---|---|
| data-collector | 4 passed |
| data-processor | 5 passed |
| rag-service | 90 passed |
| api-service (unit) | 168 passed, 40 skipped |
| deployment | 25 passed |
| model-training | 37 passed |
| workflow | 34 passed |
| **unit total** | **363 passed** |
| api-service integration, **real Postgres** | **23 passed**, 17 skipped |
| frontend static checks | passed |

The 40 unit skips and 17 integration skips are all `test_live_api.py`, which needs `API_URL` pointing at a
deployment — correctly skipped, since nothing was deployed.

**Postgres integration** ran against a disposable `postgres:16-alpine` container on port 55432, database
`betterpaws_test` (the conftest guard refuses anything not named `*_test` and refuses a Cloud SQL socket
outright). Migrations were then checked the way the new CI job does:

```
migrate            -> applied 001_schema, 002_seed_groups, 003_multi_caregiver, 004_signin
migrate --check    -> up to date
migrate            -> applied_now: []          (idempotent)
migrate --check    -> up to date
```

**Dataset and reproducibility**

| check | result |
|---|---|
| `validate_case.py --all` | 13/13 OK |
| `data_version.py --check` | up to date, 15 entries |
| `scope_build.py --check` | 959 rows rebuild identically |
| `scope_validate.py` | all checks passed |
| `scope_review_sample.py --check` | 147 rows, up to date |
| `evaluate_case.py case01` (CI smoke) | 13/13, timeline 8/8 |
| `evaluate_agent.py` | dev 111/147, test 28/28 — identical to #26 |
| pipeline compile (offline) | 3 components, 8 KB |

## Artifact consistency

Everything the write-ups claim still holds on the merged tree.

* **The dataset hashes in `trained/results.json` match the files after the merge** — `train b650f055`,
  `val 7d6c7e42`, `challenge 3b2903e3`, `gold 324de2fd`, provenance 959 — so the recorded results still
  belong to this data. Same hashes in the model metadata and in the committed Vertex run.
* **The three pipeline stages re-run on the merged tree reproduce the committed model byte for byte**
  (coefficient max difference **0.0**), select the same configuration (`model`, `C=16.0`,
  `class_weight=balanced`, 189/192 eligible), and report the same metrics: val restricted recall 0.9344,
  false refusal 0.0, macro F1 0.8901.
* Against the amd64 Vertex artifact the difference is **7.7 × 10⁻⁶**, exactly the cross-architecture figure
  `FINAL_EVALUATION.md` documents.
* **Both W&B runs resolve and carry the right metrics** — `crmzrdj1` and `1hbpsmjt`, both `finished`,
  `val/model/restricted_recall = 0.9344`, with `results.json` and `scope_model.json` attached.
* `labels_reviewed` is still `false`, and the held-out numbers are unchanged. No sealed evaluation was re-run.

## Integration checks

* **API routes** — the merged app boots and exposes **43 routes with no duplicates**, including both
  `/health` and `/health/ready` (#21) and all four `/api/auth/*` endpoints (#25).
* **Database migrations** — `schema.py` discovers migrations from the directory rather than a hardcoded
  list, so `004_signin.sql`, added by #25 *after* #21 was written, is picked up automatically. Verified the
  other direction too: with `004` rolled back, `schema.status()` reports `ok: false` and names
  `004_signin.sql`, so `/health/ready` returns 503 with the migrate command rather than letting a
  half-configured revision serve.
* **Caregiver permissions** — covered and passing: `test_viewers_and_strangers_cannot_record`,
  `test_owner_changes_a_role_and_temporary_access_ends`, `test_removed_caregiver_keeps_their_notes_on_record`
  on real Postgres, plus `test_access.py`'s editor/viewer/stranger matrix on record, timeline and invites.
* **RAG behaviour** — `scope()` is unchanged: dosing, diagnosis, treatment_change and emergency all still
  refuse, and both dietary phrasings stay `in_scope`. The dietary note appends once, is absent on unrelated
  questions, and is suppressed when the answer already defers to the vet.
* **Deployment config** — `seed` still brings the schema up to date through the same `schema.apply_pending`
  path as `migrate`, so `first` remains self-sufficient; `all` deliberately does not migrate, and
  `ready_gate` is what catches a behind database.

## Credential scan

**Clean.** No tracked `.pem`, `.key`, `.env`, credential or service-account JSON file; no AWS keys, private
key blocks, `sk-`/`ghp_`/`AIza`/`xoxb-` tokens. Two findings examined and dismissed:

* `src/rag-service/Dockerfile:13` — a 40-hex string that is a **pinned HuggingFace git revision**, next to
  the sha256 of the files it fetches.
* `betterpaws:betterpaws` in `docker-compose.yml` and the test URLs — the **local** compose default and the
  throwaway test database.

Real secrets are referenced by Secret Manager name only (`betterpaws-db-url:latest`,
`betterpaws-session-key:latest`). `setup_gcp.sh` builds the connection string from variables and writes it
to Secret Manager rather than committing it. `GOOGLE_CLIENT_ID` in `deploy_cloudrun.sh` is an OAuth **web
client id**, public by design, and the comment above it says so. A test already asserts no script ever runs
`keys create`.

One thing to decide rather than a defect: the W&B URLs in `FINAL_EVALUATION.md` and `RESULTS.md` embed the
entity `xutx-lavinia2003-harvard-university`, which is a personal account name. That is what makes the links
work; if the team would rather not have it in the repo, move the runs to a team entity before merging.

## Merge order

```bash
git checkout milestone3 && git pull

# 1. #22 first: #23 is stacked on it
gh pr merge 22 --merge

# 2. retarget #23 (its base is feat/scope-classifier, which is now merged) and merge
gh pr edit 23 --base milestone3
gh pr merge 23 --merge

# 3. #26 — independent, clean
gh pr merge 26 --merge

# 4. #21 LAST, and only after resolving its conflicts against the sign-in work
#    (main.py imports, deploy_cloudrun.sh usage + smoke; see "Conflicts" above,
#     or cherry-pick the resolutions from integration/milestone3-review)
gh pr merge 21 --merge

# 5. then, before the next deploy is considered ready:
bash src/deployment/deploy_cloudrun.sh migrate
```

#21 can equally be merged first if its conflicts are resolved on its own branch — the resolutions are
independent of #22, #23 and #26. What matters is that **#22 precedes #23** and that #21 does not go in
unresolved.

After merging, `bash src/deployment/deploy_cloudrun.sh migrate` must be run before the new revision is
ready: the live database needs `003_multi_caregiver.sql` and now `004_signin.sql`, and by design nothing
applies them automatically. `/health/ready` will return 503 and name the missing file until it is done.

## Remaining blockers

**None in the code.** The one operational prerequisite is the Cloud SQL backup in
[BACKLOG.md](BACKLOG.md), which is blocked on project-owner permissions, not on any of these four PRs.
