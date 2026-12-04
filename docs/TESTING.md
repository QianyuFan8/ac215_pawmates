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
| Unit | ~390 (Python) + 26 (frontend) | each function and route does the right thing, including failures (LLM down, bad input, wrong role) | the database, Gemini, Speech-to-Text and Cloud Storage are stubbed; no network |
| Integration | 23 DB + 17 live API + the ChromaDB tests | the API and the database agree (schema, migrations, multi-caregiver rules); RAG retrieval works on a real vector store; the API answers over HTTP | real Postgres 16, real ChromaDB, real containers; still no Gemini |
| System (end-to-end) | 9 flows × 2 screen sizes | a caregiver can record, ask, build a report and use groups in a real browser, and errors are shown, not swallowed | the whole `docker compose` stack, Chromium via Playwright; offline |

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
(cd src/api-service && uv run pytest -q --cov=app --cov-report=term-missing)    # 168 passed, 66%
(cd src/rag-service && uv run pytest -q --cov=. --cov-report=term-missing)      # 162 passed, 73%
SCOPE_REAL_MODEL=1 (cd src/rag-service && uv run pytest -q)                     # 180, real MiniLM
python tools/build_mixed_scope.py --check                                       # mixed-intent sets rebuild
(cd src/rag-service && uv run python ../../tools/eval_scope_strategies.py \
    ../../data/scope/mixed/eval.jsonl)                                          # four guards compared
SCOPE_REAL_MODEL=1 (cd src/rag-service && uv run pytest -q tests/test_scope_hybrid_real.py)  # +8, real MiniLM
(cd src/frontend-app && npm run test:unit && bash tests/check_static.sh)        # 26 passed

# 3. integration tests against a scratch Postgres (the database name must end in _test: the tests drop the schema)
docker run -d --name bp-test-db -p 5433:5432 -e POSTGRES_USER=betterpaws -e POSTGRES_PASSWORD=betterpaws \
  -e POSTGRES_DB=betterpaws_test postgres:16-alpine
(cd src/api-service && TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5433/betterpaws_test \
  uv run pytest tests/integration -q)                 # 23 passed; the 17 live API tests skip without a running stack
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
| api-service | 168 unit (+ 23 database and 17 live API integration tests, below) | Record & Reconcile agent (extraction, time parsing, the six decisions, multi-caregiver conflicts), role checks, every route with the database stubbed, sign-in, report builder, storage, LLM fallback, structured logging, schema/migration status |
| rag-service | 180 (18 of them skipped without `SCOPE_REAL_MODEL=1`) | scope rules (emergency, dosing, diagnosis, treatment change) on a labelled dataset, citation renumbering, dietary note, LLM failure falls back to an extractive answer, BM25 / RRF fusion, plus the ChromaDB integration tests below (including reopening the collection after the knowledge base is reloaded). The frozen scope classifier: artifact loading and validation (missing, malformed, wrong shape, wrong classes, non-finite, bad metadata, bad tau), the hybrid policy (rules are a floor, the model only adds), the emergency short-circuit embedding nothing, failure degrading to the rules, the hash backend disabling the classifier, `/answer` routing, and embedding reuse. `tests/test_scope_hybrid_real.py` repeats the decisions with the real artifact and real MiniLM embeddings and reproduces the Milestone 3 gold numbers; CI runs it with `SCOPE_REAL_MODEL=1`. `tests/test_scope_clauses.py` covers Phase 2B: segmentation and its bounds, emergency precedence and upgrades, the clause-vote restriction, batching, embedding reuse, strategy toggles, malformed and very long input, and failing closed when a required classifier cannot screen a question |
| data-collector, data-processor | 9 | source validation, snapshot ids, chunking, sentence overlap, dedupe |
| model-training, workflow | 83 | scope classifier stages, metrics, W&B sync, pipeline definitions compile |
| deployment | 27 | deploy and monitoring scripts generate the expected commands and policies |
| frontend-app | 26 unit + static checks; **23 browser system tests** (11 app + 12 collaborative caregiving) | `tests/unit/lib.test.js` (`npm run test:unit`, Node's built-in test runner): the helpers in `public/lib.js` that `app.js` uses: HTML escaping, error messages from failed requests and timeouts, the error card, role checks, rendering of Ask answers and their cited sources, the report date range. `tests/check_static.sh`: every request goes through `/api/`, pet data only through the pet-scoped helper, no token in `localStorage`, nginx proxy settings |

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

[`src/frontend-app/e2e/caregiver.spec.js`](../src/frontend-app/e2e/caregiver.spec.js): the collaborative
workflows, which had database-level tests but no browser coverage until now.

| Test | Checks |
|---|---|
| confirm and persist | a note is **pending** first and absent from the record; after confirming it is in the timeline, and still there after a reload |
| dismiss | a discarded note leaves the queue, never becomes a record, stays gone after a reload, and is not cited in a report |
| record to report | a confirmed note reaches the report for its own date, with an evidence link; a window ending before today excludes it |
| shared visibility | Dan sees Rita's confirmed record, **still attributed to Rita** - reading it does not reattribute it |
| reconciliation | the same episode reported twice is related to the first event rather than silently duplicated |
| permissions, viewer | controls disabled, the read-only notice shown, and a direct `POST /api/pets/{id}/messages` rejected by the backend with nothing persisted |
| permissions, editor | the same operation succeeds for an editor |
| multi-pet isolation | Mimi's record never appears under Pepper, nor in Pepper's report; switching back restores it |
| Ask, permitted | a general care question answers with `[1]` citations |
| Ask, rules refusal | a dose question gets the referral |
| **Ask, classifier-only refusal** | *"Is it okay to skip her pain medication today…"* - the regexes have no pattern for this; `SCOPE_MODE=hybrid` is what refuses it. With `SCOPE_MODE=rules` it would be answered, which is the regression this guards |
| Ask, emergency | the emergency referral, with no citations |

**Isolation.** The seeded database is shared by every test and both browser projects, so nothing deletes or
edits seeded data. Each test tags its notes with a unique marker and asserts only on rows carrying its own
marker, which makes the file order-independent and safe to re-run. Playwright gives each test a fresh
browser context, so the demo sign-in does not leak between tests. `workers: 1`, so the two projects never
write concurrently.

Run locally:

```bash
docker compose up -d --build frontend case-ingest
docker compose ps -a case-ingest     # repeat until it shows "Exited (0)": the seed job is done
cd src/frontend-app && npm ci && npx playwright install chromium && npm run test:e2e
npx playwright test e2e/caregiver.spec.js --project=desktop    # just the caregiving scenarios
```

`npx playwright show-report` opens the HTML report; `BASE_URL=https://...` runs the same tests against Cloud Run
(they add notes to the demo pet, so only against a demo deployment).

## Coverage

API and RAG run with `pytest-cov`; `[tool.coverage]` in each `pyproject.toml` sets the 50% gate and leaves the
tests themselves out of the count.

```bash
cd src/api-service && uv run pytest --cov=app --cov-report=term-missing
cd src/rag-service && uv run pytest --cov=. --cov-report=term-missing
```

| Service | Coverage (unit tests only) |
|---|---|
| api-service | 66% |
| rag-service | 73% |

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

## Collaborative caregiving system tests: outstanding work (PR #36)

These eight scenarios in [`src/frontend-app/e2e/caregiver.spec.js`](../src/frontend-app/e2e/caregiver.spec.js)
are **not merged and not passing**. They are recorded here so the remaining work is not lost. Nothing in the
Milestone 4 deployment depends on them: the deployed behaviour is covered by the existing e2e suite, the API
tests and the live verification in [DEPLOY.md](../DEPLOY.md).

Three bugs were found and fixed in the tests themselves:

1. `signInAs` clicked the settings sheet shut after switching caregiver, but `app.js` answers that change
   with `location.reload()`, so the dialog is already gone and its close button is in the DOM but invisible.
   The click then waited out the full 90 s timeout.
2. `selectPet` drove `#petsel`, which lives inside the settings dialog, and passed a `RegExp` to
   `selectOption`'s `label` option, which takes a string.
3. The saved-records sheet is a modal `<dialog>` that the helper opened and never closed, so the next click
   on the nav was intercepted by it.

**What is still unresolved**, and why this is left open rather than forced green: the tests assume that a
free-text note becomes a pending *observation* which `confirm` turns into a confirmed record. For the
phrasings these tests use, the agent instead raises a `clarify` item - the card reads "Needs an answer" -
and resolving it leaves the note under **Uncertainty** in the report rather than under **Confirmed
observations**. So the report assertion sees "No confirmed observations in this period" and the timeline
assertion finds zero matching events.

That is a question about the product's pending semantics, not something to paper over in a test. Settling it
means deciding which it is:

- the tests should use phrasings that yield a confirmable observation candidate, or answer the clarify
  question first, and the assertions should be written against the uncertainty path where that is what the
  agent produces; or
- confirming a resolved clarify item *should* produce a confirmed record, and the gap is in the API.

Until that is decided, PR #36 stays open. Do not merge it to make a milestone look complete, and do not
relax the assertions or raise the timeouts: the current failures are information.
