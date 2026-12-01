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

## Test levels

### Unit tests

One `tests/` folder per container, run with `uv run pytest` in that folder. No network, no database, no GCP.

| Container | Tests | What they cover |
|---|---|---|
| api-service | 168 unit (+ 40 integration, below) | Record & Reconcile agent (extraction, time parsing, the six decisions, multi-caregiver conflicts), role checks, every route with the database stubbed, sign-in, report builder, storage, LLM fallback, structured logging, schema/migration status |
| rag-service | 103 | scope rules (emergency, dosing, diagnosis, treatment change) on a labelled dataset, citation renumbering, dietary note, LLM failure falls back to an extractive answer, BM25 / RRF fusion, plus the ChromaDB integration tests below (including reopening the collection after the knowledge base is reloaded) |
| data-collector, data-processor | 9 | source validation, snapshot ids, chunking, sentence overlap, dedupe |
| model-training, workflow | 83 | scope classifier stages, metrics, W&B sync, pipeline definitions compile |
| deployment | 27 | deploy and monitoring scripts generate the expected commands and policies |
| frontend-app | 26 unit + static checks | `tests/unit/lib.test.js` (`npm run test:unit`, Node's built-in test runner): the helpers in `public/lib.js` that `app.js` uses: HTML escaping, error messages from failed requests and timeouts, the error card, role checks, rendering of Ask answers and their cited sources, the report date range. `tests/check_static.sh`: every request goes through `/api/`, pet data only through the pet-scoped helper, no token in `localStorage`, nginx proxy settings |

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
| rag-service | 65% |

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
