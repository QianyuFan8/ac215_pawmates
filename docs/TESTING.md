# Testing and CI

Every push and pull request runs [`.github/workflows/ci.yml`](../.github/workflows/ci.yml): four jobs, no GCP
access needed. Before that, the same lint runs on your own machine at every commit (pre-commit, below). This page
says what each level of test covers, how to run it locally, and what it does not cover.

| CI job | What runs | Fails when |
|---|---|---|
| `lint` | `ruff` on all Python (config: [`ruff.toml`](../ruff.toml)); ESLint on the frontend and the e2e tests (config: [`src/frontend-app/eslint.config.mjs`](../src/frontend-app/eslint.config.mjs)) | any lint error |
| `test` | data and case checks, unit tests of every container, the API and RAG tests with coverage, frontend unit tests and static checks, Vertex pipeline compile | a test fails, or API / RAG coverage is below 50% |
| `db-tests` | API integration tests and migrations against a throwaway Postgres 16 | a test fails or a migration is not idempotent |
| `e2e` | builds every image, `docker compose up`, waits for the seed job and `/health/ready`, runs the live API tests over HTTP, then Playwright in Chromium at desktop and phone size | a browser test fails (the report, screenshots and container logs are uploaded) |

**Where to see the results.** Every job ends with a table on the GitHub Actions run page (tests passed, failed
and skipped per suite, and API/RAG coverage against the 50% gate), written by
[`tools/ci_summary.py`](../tools/ci_summary.py) from the JUnit and coverage XML files. The same files are kept as
run artifacts: `unit-test-reports` (JUnit + `coverage.xml`) and `system-test-reports` (JUnit + the Playwright HTML
report, with screenshots and traces of any failure).

## Testing strategy

The tests follow the test pyramid: many fast unit tests, fewer integration tests, and a small set of system tests
for the user flows that matter most.

| Level | How many | What it proves | What is real, what is replaced |
|---|---|---|---|
| Lint (every commit and push) | all code | no syntax errors, unused or undefined names | nothing runs |
| Unit | Python unit tests + 41 frontend tests | each function and route does the right thing, including failures (LLM down, bad input, wrong role) | the database, Gemini, Speech-to-Text and Cloud Storage are stubbed; no network |
| Integration | 28 DB + 17 live API test cases + the ChromaDB tests | the API and the database agree (schema, migrations, multi-caregiver rules); RAG retrieval works on a real vector store; the API answers over HTTP | real Postgres 16, real ChromaDB, real containers; still no Gemini |
| System (end-to-end) | 24 browser test executions | a caregiver can record, ask, build a report and use groups in a real browser, and errors are shown, not swallowed | the whole `docker compose` stack, Chromium via Playwright; offline |

Choices behind it:

* **Everything runs offline, with no GCP and no keys.** Each service has a fallback when Gemini or Speech-to-Text is
  missing (rule-based extractor, extractive answers), and CI tests those fallbacks. So any developer, and CI, can run
  every test. Answer quality with Gemini is measured separately (see "Not covered" below).
* **Our own services run for real; third-party services are stubbed.** Postgres, ChromaDB and our containers run
  for real in the integration and system tests. Google's APIs are replaced, because they cost money and change
  their answers.
* **Test what goes wrong, not only what goes right.** For example: the LLM fails → extractive answer; the database
  is down → `/health/ready` reports it; a viewer tries to edit → 403; Ask returns 503 → the page shows a readable
  error and the button works again.
* **Safety rules have their own labelled test sets.** Emergency, dosing, diagnosis and treatment-change questions
  must get a referral instead of an answer.
* **Coverage gate: 50% on the API and RAG code** (`[tool.coverage] fail_under`). The frontend and the notebooks are
  outside the gate, as the course allows. The frontend is covered by its unit tests and the end-to-end tests instead.

## Tools

| Tool | Used for |
|---|---|
| [pytest](https://docs.pytest.org/) | all Python unit and integration tests |
| pytest-cov (coverage.py) | API and RAG coverage, the 50% gate, `coverage.xml` |
| FastAPI `TestClient` | calling every API route in-process, with the database stubbed or real |
| Postgres 16 (GitHub Actions service container) | integration tests against a real, throwaway database |
| ChromaDB (embedded) | RAG retrieval tests on a real vector store |
| Docker Compose | starting the whole stack for the system tests, the same way a developer does |
| [Playwright](https://playwright.dev/) | system tests in Chromium, desktop and Pixel 7 sizes, with screenshots and traces on failure |
| `node:test` (Node's built-in test runner) | frontend unit tests (`public/lib.js`) |
| ruff, ESLint | lint (ruff implements Flake8's pycodestyle and pyflakes rules) |
| pre-commit | lint and quick checks before each commit |
| GitHub Actions + [`tools/ci_summary.py`](../tools/ci_summary.py) | running everything on each push and PR; the results table on the run page |

## Run all tests locally (same as CI)

You need Python 3.11, [uv](https://docs.astral.sh/uv/), Node 22 and Docker. From the repo root:

```bash
# 1. lint
uvx ruff@0.8.6 check .
(cd src/frontend-app && npm ci && npm run lint)

# 2. unit tests (one environment per container; uv creates it on first run)
for S in data-collector data-processor deployment model-training workflow; do (cd src/$S && uv run pytest -q); done
(cd src/api-service && uv run pytest -q --cov=app --cov-report=term-missing)    # 174 passed, 45 skipped, 66%
(cd src/rag-service && uv run pytest -q --cov=. --cov-report=term-missing)      # 162 passed, 18 skipped
(cd src/rag-service && SCOPE_REAL_MODEL=1 uv run pytest -q)                     # 180 passed, real MiniLM
python tools/build_mixed_scope.py --check                                       # mixed-intent sets rebuild
(cd src/rag-service && uv run python ../../tools/eval_scope_strategies.py \
    ../../data/scope/mixed/eval.jsonl)                                          # four guards compared
(cd src/rag-service && SCOPE_REAL_MODEL=1 uv run pytest -q tests/test_scope_hybrid_real.py)  # real MiniLM only
(cd src/frontend-app && npm run test:unit && bash tests/check_static.sh)        # 41 passed

# 3. integration tests against a scratch Postgres (the database name must end in _test: the tests drop the schema)
docker run -d --name bp-test-db -p 5433:5432 -e POSTGRES_USER=betterpaws -e POSTGRES_PASSWORD=betterpaws \
  -e POSTGRES_DB=betterpaws_test postgres:16-alpine
(cd src/api-service && TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5433/betterpaws_test \
  uv run pytest tests/integration -q)                 # 28 passed; the live API tests skip without a running stack
docker rm -f bp-test-db

# 4. system tests: the whole stack + live API tests + Playwright (see "System (end-to-end) tests" below)
docker compose up -d --build frontend case-ingest
docker compose ps -a case-ingest     # repeat until it shows "Exited (0)"
(cd src/api-service && API_URL=http://localhost:8000 EXPECT_LLM=0 uv run pytest -q tests/integration/test_live_api.py)
(cd src/frontend-app && npx playwright install chromium && npm run test:e2e)
docker compose down
```

The sections below go through each level in detail.

## Test levels

### Unit tests

One `tests/` folder per container, run with `uv run pytest` in that folder. No network, no database, no GCP.

| Container | Tests | What they cover |
|---|---|---|
| api-service | 174 unit, 45 skipped (+ 28 database and 17 live API integration tests, below) | Record & Reconcile agent (extraction, time parsing, the six decisions, multi-caregiver conflicts), role checks, every route with the database stubbed, sign-in, report builder, storage, LLM fallback, structured logging, schema/migration status |
| rag-service | 180 (18 of them skipped without `SCOPE_REAL_MODEL=1`) | scope rules (emergency, dosing, diagnosis, treatment change) on a labelled dataset, citation renumbering, dietary note, LLM failure falls back to an extractive answer, BM25 / RRF fusion, plus the ChromaDB integration tests below (including reopening the collection after the knowledge base is reloaded). The frozen scope classifier: artifact loading and validation (missing, malformed, wrong shape, wrong classes, non-finite, bad metadata, bad tau), the hybrid policy (rules are a floor, the model only adds), the emergency short-circuit embedding nothing, failure handling that falls back to rules in optional mode and returns HTTP 503 for unscreened requests when the classifier is required, the hash backend disabling the classifier, `/answer` routing, and embedding reuse. `tests/test_scope_hybrid_real.py` repeats the decisions with the real artifact and real MiniLM embeddings and reproduces the Milestone 3 gold numbers; CI runs it with `SCOPE_REAL_MODEL=1`. `tests/test_scope_clauses.py` covers Phase 2B: segmentation and its bounds, emergency precedence and upgrades, the clause-vote restriction, batching, embedding reuse, strategy toggles, malformed and very long input, and failing closed when a required classifier cannot screen a question |
| data-collector, data-processor | 9 | source validation, snapshot ids, chunking, sentence overlap, dedupe |
| model-training, workflow | 83 | scope classifier stages, metrics, W&B sync, pipeline definitions compile |
| deployment | 27 | deploy and monitoring scripts generate the expected commands and policies |
| frontend-app | 41 unit + static checks | `tests/unit/lib.test.js` (`npm run test:unit`, Node's built-in test runner): the helpers in `public/lib.js` that `app.js` uses: HTML escaping, error messages from failed requests and timeouts, the error card, role checks, rendering of Ask answers and their cited sources, the report date range. `tests/check_static.sh`: every request goes through `/api/`, pet data only through the pet-scoped helper, no token in `localStorage`, nginx proxy settings |

### Integration tests

| Test | Runs against | How to run |
|---|---|---|
| `src/api-service/tests/integration/test_*_db.py` | a real Postgres, schema rebuilt from `db/init/*.sql`; the API through FastAPI's test client | `TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/betterpaws_test uv run pytest tests/integration` (the database name must end in `_test`: the tests drop the schema) |
| `src/rag-service/tests/test_integration_chroma.py` | an embedded ChromaDB in a temp folder; real retrieval in all four modes and the `/answer`, `/stats`, `/health` endpoints | part of `uv run pytest` in `src/rag-service` |
| `src/api-service/tests/integration/test_live_api.py` | a running deployment over HTTP (CI: the compose stack) | `API_URL=http://localhost:8000 EXPECT_LLM=0 uv run pytest tests/integration/test_live_api.py`; against Cloud Run leave out `EXPECT_LLM=0`, so it also checks that Gemini answered |
| migrations | empty Postgres | `python -m app.scripts.migrate` twice, then `--check` (CI `db-tests`) |

### System (end-to-end) tests

[`src/frontend-app/e2e/app.spec.js`](../src/frontend-app/e2e/app.spec.js): a real browser against the whole stack
(nginx → FastAPI → Postgres, bp-rag → ChromaDB), offline (no LLM key, no Speech-to-Text). Each test runs twice,
at desktop size and on a Pixel 7 viewport.

| Test | Checks |
|---|---|
| home | the seeded pet, its condition, the timeline and the demo caregiver switcher |
| record | a typed note goes through the agent; the decision is shown; no error state |
| ask | a care question returns an answer with `[1]` citations and source links |
| ask, emergency | a seizure question gets the emergency referral, not an answer |
| report | the visit report renders with citations to notes; the PDF downloads |
| groups | recommended groups load |
| error states | a 503 from Ask shows a readable error and re-enables the button; an API failure on load shows "Try again", which recovers |
| layout | no horizontal scrolling and the bottom navigation is visible |

Run locally:

```bash
docker compose up -d --build frontend case-ingest
docker compose ps -a case-ingest     # repeat until it shows "Exited (0)": the seed job is done
cd src/frontend-app && npm ci && npx playwright install chromium && npm run test:e2e
```

`npx playwright show-report` opens the HTML report; `BASE_URL=https://...` runs the same tests against Cloud Run
(they add notes to the demo pet, so only against a demo deployment).

## Validated test counts

Every number here is read from one CI run's own log: **`94705e2`**, [run
47249404622](https://github.com/QianyuFan8/ac215_pawmates/actions/runs/47249404622), where all four jobs
passed. Durations: `lint` 13s, `db-tests` 33s, `test` 1m, `e2e` 3m.

| Suite | Passed | Skipped |
|---|---|---|
| data-collector | 4 | — |
| data-processor | 5 | — |
| deployment | 27 | — |
| model-training | 37 | — |
| workflow | 46 | — |
| api-service unit | 174 | 45 |
| rag-service unit | 180 | — |
| frontend unit (`node --test`) | 41 | — |
| Postgres integration (`db-tests`) | 28 | 17 |
| Live API against the compose stack | 16 | 1 |
| Playwright browser tests | 24 | — |
| **Total** | **582** | **63** |

Coverage from the same run: api-service **65.94%**, rag-service **73.96%**, against a 50% gate.

| All four checks green | api-service coverage | rag-service coverage |
|:---:|:---:|:---:|
| <img src="screenshots/m4_10_ci_pass.png" width="300" alt="Four GitHub Actions checks passing"> | <img src="screenshots/m4_11a_api_coverage.png" width="300" alt="API coverage 65.94%"> | <img src="screenshots/m4_11b_rag_coverage.png" width="300" alt="RAG coverage 73.96%"> |
| `lint`, `test`, `db-tests`, `e2e` on `94705e2` | 174 passed, 45 skipped, total 65.94% | 180 passed, total 73.96%; `scope_classifier.py` 99% (156 statements, 2 missed) |

All three are from that one run, so the figures in the table above and in the images agree line for line.

Separately, 17/17 live API tests pass against the **deployed** service, which is the earlier commit
`63eaf67` ([DEPLOY.md](../DEPLOY.md#production-state-last-verified-2026-12-03)). The browser-test count rose
from 22 on `63eaf67` to 24 here, because the conversation-history feature merged after the deployment added
its own `ask conversations` test, which now passes.

### What these counts exclude

* **PR #36, the collaborative caregiving system tests.** Eight scenarios, still unmerged and still not
  passing. They are **not** in any figure above, and no part of them runs in CI on `milestone4`. See
  [Written but not merged](#written-but-not-merged-collaborative-caregiving-system-tests-pr-36).

Nothing above is excluded for failing on the branch: `94705e2` is green on all four jobs. Note that it is
**not** the deployed commit - production runs `63eaf67`, and the conversation-history feature counted here is
merged but not deployed.

## Coverage

API and RAG run with `pytest-cov`; `[tool.coverage]` in each `pyproject.toml` sets the 50% gate and leaves the
tests themselves out of the count.

```bash
cd src/api-service && uv run pytest --cov=app --cov-report=term-missing
cd src/rag-service && uv run pytest --cov=. --cov-report=term-missing
```

| Service | Coverage (unit tests only) |
|---|---|
| api-service | 65.94% |
| rag-service | 73.96% |

Both figures are from the CI run on `94705e2`, where all four jobs passed; the 50% gate is met by both. See
[Validated test counts](#validated-test-counts) for the full per-suite breakdown, the run link and the
screenshots of these two numbers.

The XML reports are kept as the `coverage` artifact of each CI run. In api-service the lowest numbers are the
one-shot scripts (`seed.py`, `migrate.py`, exercised by the e2e and db-tests jobs instead), the Google
Speech-to-Text client and the Postgres store (covered by the integration tests, which are not counted in the
gate). In rag-service they are the offline evaluation jobs under `pipeline/`.

## Lint

```bash
uvx ruff@0.8.6 check .                         # from the repo root
cd src/frontend-app && npm ci && npm run lint
```

ruff implements Flake8's pycodestyle (`E`) and pyflakes (`F`) rules with the same codes, so it is used in place
of Flake8.

`ruff.toml` turns on pycodestyle errors and pyflakes (unused imports and variables, undefined names, lambda
assignment). Two style rules are off on purpose: several statements on one line (`E702`) and single-letter
names like `l` (`E741`).

## Before every commit: pre-commit

[`.pre-commit-config.yaml`](../.pre-commit-config.yaml) runs in seconds on your machine at each `git commit` and
stops the commit if a check fails:

| Hook | Checks |
|---|---|
| `check-yaml`, `check-json`, `check-merge-conflict` | config files parse; no leftover conflict markers |
| `detect-private-key` | no private key (for example a service-account key) is committed |
| `check-added-large-files` | nothing over 2 MB (models, audio, datasets go to Cloud Storage) |
| `ruff` | Python lint, same version and `ruff.toml` as CI |
| `eslint (frontend)`, `frontend unit tests` | only when frontend JS changed |

```bash
pip install pre-commit && pre-commit install    # once, from the repo root
cd src/frontend-app && npm ci                   # once, for the ESLint and frontend hooks
pre-commit run --all-files                      # by hand, on every file
```

Python unit tests are not in the hook (every service has its own `uv` environment; too slow per commit) and a hook
can be skipped with `--no-verify`, so CI runs lint again and every test.

## Not covered by automated tests

* Voice notes in the browser (microphone permission) and Google Speech-to-Text: covered by `tools/asr_wer_eval.py`
  on the recorded cases and by hand on Cloud Run.
* Gemini output quality: CI runs without an LLM key, so it tests the fallbacks; answer and extraction quality are
  measured in [AGENT_EVALUATION.md](AGENT_EVALUATION.md) and [src/workflow/RAG_RESULTS.md](../src/workflow/RAG_RESULTS.md).
* Google sign-in: the flow is unit-tested with a stubbed token check; CI runs in demo mode.

## Written but not merged: collaborative caregiving system tests (PR #36)

Eight browser scenarios covering the multi-caregiver workflows — pending then confirmed, dismissal, record to
report, a second caregiver's view and attribution, reconciliation of a repeated episode, viewer versus editor
permissions, and pet isolation — were written on the branch `milestone4-caregiver-e2e`
([PR #36](https://github.com/QianyuFan8/ac215_pawmates/pull/36)). **They are not merged and not passing, and
they are not part of the Milestone 4 test counts below or in the coverage figures.**

They are recorded here so the work is not lost and the state is not mistaken for complete. Nothing deployed
depends on them: the shipped behaviour is covered by the existing e2e suite, the API and RAG tests, and the
live verification in [DEPLOY.md](../DEPLOY.md#classifier-verification-in-production).

Three bugs in the tests themselves were found and fixed on that branch:

1. `signInAs` clicked the settings sheet shut after switching caregiver, but `app.js` answers that change
   with `location.reload()`, so the dialog is already gone and its close button is in the DOM but not
   visible. The click waited out the full 90 s timeout.
2. `selectPet` drove `#petsel`, which lives inside the settings dialog, and passed a `RegExp` to
   `selectOption`'s `label` option, which takes a string.
3. The saved-records sheet is a modal `<dialog>` that the helper opened and never closed, so the next click
   on the nav was intercepted by it.

**What remains open is a question, not a known defect.** These tests were written assuming a free-text note
becomes a pending *observation* that `confirm` turns into a confirmed record. For the phrasings they use,
the agent instead raises a `clarify` item — the card reads "Needs an answer" — and resolving it leaves the
note under **Uncertainty** in the report rather than under **Confirmed observations**. The report is
reporting that accurately; the assertion simply expected the other path.

Whether that is correct product behaviour or a gap has not been determined, and it is **not** currently
classified as a production defect. It is carried as a Milestone 5 investigation: see
[BACKLOG.md](BACKLOG.md#milestone-5-backlog). PR #36 stays open until that investigation settles which of
the two readings holds. It should not be merged to make a milestone look complete, and its assertions should
not be relaxed or its timeouts raised: the failures are information.
