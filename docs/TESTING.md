# Testing and CI

Every pull request, and every push to `main`, runs [`.github/workflows/ci.yml`](../.github/workflows/ci.yml): four
test jobs, no GCP access needed. On `main`, qualifying changes deploy to Kubernetes after the test and retraining checks
([DEPLOY_K8S.md → Continuous deployment](../DEPLOY_K8S.md#continuous-deployment)). Before that, the same lint runs on your own machine at every commit (pre-commit, below). This page
says what each level of test covers, how to run it locally, and what it does not cover.

| CI job | What runs | Fails when |
|---|---|---|
| `lint` | `ruff` on all Python (config: [`ruff.toml`](../ruff.toml)); ESLint on the frontend and the e2e tests (config: [`src/frontend-app/eslint.config.mjs`](../src/frontend-app/eslint.config.mjs)) | any lint error |
| `test` | data and case checks, unit tests of every container with coverage, frontend unit tests and static checks, Vertex pipeline compile | a test fails, or any Python container's coverage is below 70% |
| `db-tests` | API integration tests and migrations against a throwaway Postgres 16 | a test fails or a migration is not idempotent |
| `e2e` | builds every image, `docker compose up`, waits for the seed job and `/health/ready`, runs the live API tests over HTTP, then Playwright in Chromium at desktop and phone size | a browser test fails (the report, screenshots and container logs are uploaded) |

**Where to see the results.** Every job ends with a table on the GitHub Actions run page (tests passed, failed
and skipped per suite, and each Python container's coverage against the 70% gate), written by
[`tools/ci_summary.py`](../tools/ci_summary.py) from the JUnit and coverage XML files. The same files are kept as
run artifacts: `unit-test-reports` (JUnit + `coverage.xml`) and `system-test-reports` (JUnit + the Playwright HTML
report, with screenshots and traces of any failure).

## Testing strategy

The tests follow the test pyramid: many fast unit tests, fewer integration tests, and a small set of system tests
for the user flows that matter most.

| Level | How many | What it proves | What is real, what is replaced |
|---|---|---|---|
| Lint (every commit and push) | all code | no syntax errors, unused or undefined names | nothing runs |
| Unit | Python and frontend unit tests (counts below) | each function and route does the right thing, including failures (LLM down, bad input, wrong role) | the database, Gemini, Speech-to-Text and Cloud Storage are stubbed; no network |
| Integration | Database, live API and ChromaDB tests (counts below) | the API and the database agree (schema, migrations, multi-caregiver rules); RAG retrieval works on a real vector store; the API answers over HTTP | real Postgres 16, real ChromaDB, real containers; still no Gemini |
| System (end-to-end) | Playwright app, caregiving and responsive tests (counts below) | a caregiver can record, ask, build a report and use groups in a real browser; caregivers share, confirm and are kept apart by role and pet; and errors are shown, not swallowed | the whole `docker compose` stack, Chromium via Playwright; offline |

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
* **Coverage gate: 70% of lines in every Python container** (`[tool.coverage] fail_under` in each
  `pyproject.toml`): the API, the RAG service and the backend jobs (data collection and processing, model
  training, the Vertex pipelines, the deployment scripts). The frontend is outside the gate, as the course allows. The frontend is covered by its unit tests and the end-to-end tests instead.

## Tools

| Tool | Used for |
|---|---|
| [pytest](https://docs.pytest.org/) | all Python unit and integration tests |
| pytest-cov (coverage.py) | coverage of every Python container, the 70% gate, `coverage.xml` |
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
(cd src/api-service && uv run pytest -q --cov=app --cov-report=term-missing)    # 292 passed, 66 skipped, ~74%
(cd src/rag-service && uv run pytest -q --cov=. --cov-report=term-missing)      # 175 passed, 18 skipped
(cd src/rag-service && SCOPE_REAL_MODEL=1 uv run pytest -q)                     # 203 passed, real MiniLM
python tools/build_mixed_scope.py --check                                       # mixed-intent sets rebuild
(cd src/rag-service && uv run python ../../tools/eval_scope_strategies.py \
    ../../data/scope/mixed/eval.jsonl)                                          # four guards compared
(cd src/rag-service && SCOPE_REAL_MODEL=1 uv run pytest -q tests/test_scope_hybrid_real.py)  # real MiniLM only
(cd src/frontend-app && npm run test:unit && bash tests/check_static.sh)        # 89 passed

# 3. integration tests against a scratch Postgres (the database name must end in _test: the tests drop the schema)
docker run -d --name bp-test-db -p 5433:5432 -e POSTGRES_USER=betterpaws -e POSTGRES_PASSWORD=betterpaws \
  -e POSTGRES_DB=betterpaws_test postgres:16-alpine
(cd src/api-service && TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5433/betterpaws_test \
  uv run pytest tests/integration -q)                 # 49 passed; the live API tests skip without a running stack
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
| api-service | See validated counts | Record & Reconcile agent (extraction, time parsing, the six decisions, multi-caregiver conflicts), role checks, every route with the database stubbed (including Ask with a pet: only that pet's record is sent, 404 and no RAG call for a pet the caller cannot see), sign-in, report builder, storage, LLM fallback, structured logging, schema/migration status |
| rag-service | See validated counts | scope rules (emergency, dosing, diagnosis, treatment change) on a labelled dataset, citation renumbering, dietary note, LLM failure falls back to an extractive answer, the pet record in the prompt (`tests/test_pet_context.py`: dose questions never see doses, query expansion for "her condition", the context floor, the record-only answer, `personalized`, input bounds), BM25 / RRF fusion, plus the ChromaDB integration tests below (including reopening the collection after the knowledge base is reloaded). The frozen scope classifier: artifact loading and validation (missing, malformed, wrong shape, wrong classes, non-finite, bad metadata, bad tau), the hybrid policy (rules are a floor, the model only adds), the emergency short-circuit embedding nothing, failure handling that falls back to rules in optional mode and returns HTTP 503 for unscreened requests when the classifier is required, the hash backend disabling the classifier, `/answer` routing, and embedding reuse. `tests/test_scope_hybrid_real.py` repeats the decisions with the real artifact and real MiniLM embeddings and reproduces the Milestone 3 gold numbers; CI runs it with `SCOPE_REAL_MODEL=1`. `tests/test_scope_clauses.py` covers Phase 2B: segmentation and its bounds, emergency precedence and upgrades, the clause-vote restriction, batching, embedding reuse, strategy toggles, malformed and very long input, and failing closed when a required classifier cannot screen a question |
| data-collector, data-processor | See validated counts | source validation, snapshot ids, chunking, sentence overlap, dedupe |
| model-training, workflow | See validated counts | scope classifier stages, metrics, W&B sync, pipeline definitions compile |
| deployment | See validated counts | deploy and monitoring scripts generate the expected commands and policies |
| frontend-app | See validated counts + static checks | `tests/unit/lib.test.js` (`npm run test:unit`, Node's built-in test runner): the helpers in `public/lib.js` that `app.js` uses: HTML escaping, error messages from failed requests and timeouts, the error card, role checks, rendering of Ask answers and their cited sources, the report date range, and when a note had nothing to record. `tests/check_static.sh`: every request goes through `/api/`, pet data only through the pet-scoped helper, no token in `localStorage`, nginx proxy settings |

### Integration tests

| Test | Runs against | How to run |
|---|---|---|
| `src/api-service/tests/integration/test_*_db.py` | a real Postgres, schema rebuilt from `db/init/*.sql`; the API through FastAPI's test client | `TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/betterpaws_test uv run pytest tests/integration` (the database name must end in `_test`: the tests drop the schema) |
| `src/rag-service/tests/test_integration_chroma.py` | an embedded ChromaDB in a temp folder; real retrieval in all four modes and the `/answer`, `/stats`, `/health` endpoints | part of `uv run pytest` in `src/rag-service` |
| `src/api-service/tests/integration/test_live_api.py` | a running deployment over HTTP (CI: the compose stack) | `API_URL=http://localhost:8000 EXPECT_LLM=0 uv run pytest tests/integration/test_live_api.py`; for an authorized isolated cloud test environment, omit `EXPECT_LLM=0` to check Gemini; verify ingress compatibility first |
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
| saved reports and range | saved reports are listed under "Saved reports" with the period as the title, the generation date and a right-aligned Download PDF at both sizes; a backwards or incomplete range shows an error and sends no request; an empty list explains itself |
| no pet yet | Report and Record explain that a pet must be added or joined, offer Add a pet, and request nothing |
| records calendar | the year and month pickers jump to any month (Feb 29 kept in a leap year), the arrows cross a year boundary, Today returns, and a jump fetches the timeline once |
| groups | recommended groups load |
| newsletter | important articles take the same column width as regular news, fill left to right, and carry the highlight on each card rather than a full-width panel |
| group discussion | on a fixed clock and time zone: own messages on the right by user id (another member with the same name stays on the left); time separators for the first message, a new day and a gap over five minutes; one name and avatar per group; opens at the latest message; a refresh keeps an older reading position and offers the latest; blank text cannot be sent; a failed send keeps the text; Enter sends on desktop and Shift+Enter or a phone keyboard adds a line; one message per click; reporting from the menu asks first, Cancel sends nothing and Escape closes it; the menu of a short message stays whole inside the message list, opens upwards at the list's bottom edge and closes when the list scrolls |
| Ask with a pet | the selected pet's id is sent and an answer that used its record is marked "Uses Mimi's record" (stubbed response) |
| error states | a 503 from Ask shows a readable error and re-enables the button; an API failure on load shows "Try again", which recovers |
| layout | no horizontal scrolling and the bottom navigation is visible |

#### Collaborative caregiving tests

[`src/frontend-app/e2e/caregiver.spec.js`](../src/frontend-app/e2e/caregiver.spec.js): the multi-caregiver
workflows in the browser (written in PR #36). Each test that records notes first creates **its own pet** through
the API and invites the caregivers it needs with the real invite flow, so its timeline, queue and report hold
only its own notes. That makes the file safe to re-run on the same database and independent of order and of
the two screen sizes.

| Test | Checks |
|---|---|
| confirm and persist | a note is **pending** first and absent from saved records; after Confirm it is saved, and still there after a reload |
| dismiss | a discarded note leaves the queue, never becomes a record, and a report for today cites nothing |
| record to report | a confirmed note reaches the report for today with an evidence link; a window ending before today cites nothing |
| shared visibility | Dan sees Rita's confirmed record, **still attributed to Rita** |
| reconciliation | the same episode from a second caregiver is related to the first event (one event, cited by both), not saved twice |
| clarification answered | "She vomited the other day" gets "Which day...?"; answering it saves the event as a confirmed record, not an uncertainty |
| nothing to record | a note with no symptom, meal or care event says "Nothing was saved" instead of looking saved |
| permissions, viewer | read-only controls and notice; a direct `POST /api/pets/{id}/observations/text` with the viewer's own session gets 403 and nothing is stored |
| permissions, editor | the same note from an editor goes through |
| multi-pet isolation | a record for one pet never appears under another, nor in its report; switching back restores it |
| group discussion, two caregivers | Dan posts in a group: his message is his own (right, no name); after switching to Rita, who previews without joining, it is Dan's (left, named, reportable) and she has no composer |
| Ask, permitted / dose / classifier-only refusal / emergency | a care question is answered with `[1]` citations; a dose question and *"Is it okay to skip her pain medication today..."* (no regex matches it, `SCOPE_MODE=hybrid` refuses it) get the referral; an emergency is referred |

Why the first version of these tests failed (PR #36), all in the tests, not the app: the timeline shows facts,
not the note's words, so a marker appended to the note could not be found there; several tests recorded the
same sentence on a shared pet, which the agent correctly merged into one episode, so no new pending card
appeared; "She seems brighter today" contains nothing to record; the viewer test posted to a route that does
not exist (405); and the settings gear is only on Home. Investigating the last-but-one showed a real gap,
fixed with it: such a note used to get no reply at all.

Run locally:

```bash
docker compose up -d --build frontend case-ingest
docker compose ps -a case-ingest     # repeat until it shows "Exited (0)": the seed job is done
cd src/frontend-app && npm ci && npx playwright install chromium && npm run test:e2e
```

`npx playwright show-report` opens the HTML report; `BASE_URL=https://...` can target a separate deployment. These tests write data; never point them at shared production demo pets.

## Validated test counts

Results from the final release `fc3a814` on `main` ([CI run 49641616715](https://github.com/QianyuFan8/ac215_pawmates/actions/runs/49641616715)), which passed every job and deployed to GKE. CI re-measures every number on each run and fails below 70% coverage in any Python container.

| Suite | Passed | Skipped | Coverage |
|---|---|---|---:|
| data-collector | 11 | — | 98.21% |
| data-processor | 14 | — | 94.57% |
| deployment | 60 | — | 90.45% |
| model-training | 50 | — | 84.39% |
| workflow | 46 | — | 76.74% |
| api-service unit | 292 | 66 | 74.07% |
| rag-service unit (`SCOPE_REAL_MODEL=1`) | 203 | — | 74.85% |
| frontend unit (`node --test`) | 89 | — | |
| Postgres integration (`db-tests`) | 49 | 17 | |
| Live API against the compose stack | 16 | 1 | |
| Playwright browser tests (desktop + Pixel 7) | 103 | 21 | |

The skipped browser tests are the responsive and sign-in page tests in the Pixel 7 project: they set their own
viewport sizes, so they run in the desktop project only.

### Responsive layout tests

[`src/frontend-app/e2e/responsive.spec.js`](../src/frontend-app/e2e/responsive.spec.js) pins the layout at 390, 768,
1024, 1280, 1440 and 1920 px: which navigation each width shows (bottom bar, rail, sidebar), that no screen scrolls
sideways, that exactly one Settings control is offered, that resizing keeps the open screen and pet, that a
full-height view opens as a panel on the right with the app dimmed behind it, and that a suggested Ask question
fills the question box without sending it. Since the final UI round it also checks that switching caregiver at 1280 and 768 px opens Home with
the new caregiver's pet and clears the previous screen and typed text, that refresh and resize keep the screen, that desktop Groups shows
discovery and participation side by side, that Record updates the calendar after confirmation, and that selecting a
date filters records while the Saved records panel shows the full history at any width. The phone layout itself is also exercised by every other spec in the
Pixel 7 project.

[`src/frontend-app/e2e/landing.spec.js`](../src/frontend-app/e2e/landing.spec.js) measures element positions on the
public sign-in page at 1280x650, 1366x650, 1440x800, 1920x1080, 1024x768, 768x1024 and 390x844 browser viewports,
with the API and Google's script stubbed (a stand-in draws the button at the size `renderButton` was asked for). It
checks:

* the sign-in controls form one column, with "or" between them;
* Google's button is 40 px high, as wide as the email field up to Google's 400 px limit, and centred under it;
* the form's fields are on the first screen, and nothing scrolls sideways;
* from 1024 px, the headline and introduction sit above the card and no wider than it, the artwork is in the
  right column, centred against the headline-to-card stack, and the four features are a separate section below,
  spanning a centred container of at most 1160 px (four in a row from 1200 px, 2 x 2 below that);
* the desktop layout does not change with the window height, so shorter windows scroll to the features;
* below 1024 px, the form comes before the artwork, and the features follow it;
* Create an account still switches the form.

Real Google sign-in is checked by hand in production.

### Group access and demo protection tests

`src/api-service/tests/test_groups_demo.py` checks that anonymous requests to the group endpoints are refused
(401 under Google sign-in), that a signed-in caregiver can preview a group before joining but must join to post,
that reporting hides a message once and returns 404 for unknown ids, and which households count as seeded demo
households (case profiles, demo-owned pets only, switchable off). `tests/integration/test_demo_protection_db.py`
runs against a real Postgres: seeded caregivers cannot be removed, changed or leave, the seeded profile and photo
cannot be changed, recording and invitations still work, invited visitors stay manageable, and a real account's pet
is unaffected. The browser test on Home checks that a seeded demo pet hides its edit and photo actions while a
visitor's own pet keeps them.

### Pet profile form tests

The Add a pet and Edit pet form keeps the stored data as it was: sex and reproductive status are two controls but
one `pets.sex` text ("female (spayed)", "male (intact)", "female" when the status is unknown, "spayed or neutered"
or "intact" when the sex is unknown), and an untouched value is saved unchanged. Diagnosed conditions that match a
condition pack are sent by code (so their vet notes, note types, group tags and newsletter ranking are kept), and
the rest by name. `tests/unit/lib.test.js` covers reading and writing every sex and status combination, older
values such as "FS", search by name and abbreviation (CKD, HCM, FIV), choosing and removing several conditions,
duplicates in any case, custom conditions, a pet's stored conditions when edited, and breed suggestions.
`tests/integration/test_pet_details_db.py` covers creating a pet with pack and custom conditions, editing without
losing custom conditions or vet notes, an empty list, the size limits, and that only the owner can edit (an
editor and a viewer get 403). `e2e/app.spec.js` drives the form: the status label following the sex, breed and
condition search with the keyboard and taps, a refused duplicate, a removed chip, and an edit that keeps a stored
"FS" value.

### Pet Care News tests

`src/api-service/tests/test_newsfeed.py` runs the newsletter pipeline on a labelled fixture
(`tests/data/news_labelled.json`: local events, national research, recalls, a state policy change, obituaries,
"dead cat bounce" market news, a bakery, a social post, an out-of-state adoption event, a duplicate, a sports
headline, a sensational claim and an embedded instruction), with Gemini replaced by the labelled verdicts. It covers
prefiltering, schema validation of model answers, acceptance by place, importance (including the pet-specific choice
of the three highlights), ranking, malformed or failed model answers, the keyword fallback, cache isolation from
pet data, ignored old cache rows, the stale-feed limit, `updated_at` and waiting for a feed another request is
building. `tests/integration/test_newsletter_db.py` checks against a real Postgres that four concurrent cold
requests build the feed once. The labelled fixture can also be sent to real Gemini for an evaluation; in December
2026 all 17 labels matched. In the frontend, `tests/unit/lib.test.js` covers the article tags (category, pet
relevance only for a matched condition, geography, at most three) and `e2e/app.spec.js` the Near me default, a
remembered search area, the important-updates layout, tags, the full title and the source link.

### Report citation tests

`src/api-service/tests/test_report.py` covers the numbered evidence: numbering by first appearance, the same note
keeping its number, adjacent and repeated markers collapsing into one bracket, unknown ids never numbered or shown,
uncited notes still numbered for the Evidence section, the Evidence entries in citation order with author and time,
PDF numbers linking to their entries, and `build()` rendering the PDF from the very list it returns to the app.
`tests/unit/lib.test.js` checks the same rules in the browser code, and the summary instruction that a period
without notes is "nothing recorded", not "no symptoms".

Historical CI and Cloud Run verification evidence remains in the repository and [legacy deployment guide](../DEPLOY.md). It does not represent current coverage or the current deployment.

## Coverage

Every Python container runs its unit tests with `pytest-cov`. `[tool.coverage]` in each `pyproject.toml` sets
`fail_under = 70` (the Milestone 5 requirement) and leaves the tests themselves out of the count, so CI fails
if any container drops below 70% of lines. The run page shows all seven numbers.

```bash
cd src/api-service && uv run pytest --cov=app --cov-report=term-missing
cd src/rag-service && SCOPE_REAL_MODEL=1 uv run pytest --cov=. --cov-report=term-missing   # as CI runs it
cd src/<container> && uv run pytest --cov=. --cov-report=term-missing    # data-collector, data-processor,
                                                                         # deployment, model-training, workflow
```

| Container | Lines covered |
|---|---:|
| api-service | 74.07% |
| rag-service | 74.85% |
| data-collector | 98.21% |
| data-processor | 94.57% |
| deployment | 90.45% |
| model-training | 84.39% |
| workflow | 76.74% |

Reference values for the December 13 release; see [Validated test counts](#validated-test-counts).

### What is not unit-tested, and where it is tested instead

Reference list of modules below 80% and uncovered functions; refresh from the final coverage report:

| Container | Module | Lines | Why it is low | Covered instead by |
|---|---|---:|---|---|
| api-service | `scripts/seed.py`, `scripts/migrate.py` | 0% | one-shot jobs that need a database | `migrate` runs in `db-tests` and at every stack start; `seed` is the `case-ingest` job in `e2e` |
| api-service | `scripts/db_inspect.py` | 0% | a manual debugging tool | not tested |
| api-service | `agent/pg_store.py` (27%), `db.py` (50%) | | the Postgres store (`create_event`, `update_event`, `_with_authors`, `pet_lock`, the pending-action helpers) and the connection pool (`pool`, `tx`, `q`) | the `db-tests` integration tests, which run against real Postgres but are not counted in the gate |
| api-service | `routers/observations.py` (67%), `routers/pets.py` (73%) | | the parts that need a real database or speech-to-text: `post_audio`, `store_audio`, `message_audio` (voice notes), `process_held` and `_hold_for_wrong_pet` (a note about another pet), `versions` (event history), invite acceptance, caregiver role changes | `db-tests`, the live API tests and the browser tests; voice notes by hand in production |
| api-service | `auth.py` (23%), `storage.py` (77%), `signin.py` (77%) | | `id_token_headers` (service-to-service ID tokens, used by the Cloud Run fallback; on GKE the services call each other inside the cluster), the Cloud Storage backend, Google sign-in token checks | need Google credentials; checked by hand in production |
| rag-service | `pipeline/eval_scope.py`, `pipeline/retrieve_demo.py`, `pipeline/eval_ask.py` (0%), `pipeline/eval_retrieval.py` (32%) | | offline evaluation jobs | run as the `scope-eval`, `retrieval-demo` and `retrieval-eval` compose jobs; their metrics are reported in [src/workflow/RAG_RESULTS.md](../src/workflow/RAG_RESULTS.md). `eval_ask` needs an LLM and is run by hand; see [ASK_EVALUATION.md](ASK_EVALUATION.md) |
| rag-service | `vectordb.py` | 78% | the HTTP client to the ChromaDB container and its Cloud Run ID token | the compose stack (`e2e`) |
| deployment | `setup_monitoring.py` | 79% | the calls that create alert policies in a live project | not tested beyond the generated commands |
| model-training | `stages.py` (75%), `wandb_sync.py` (47%) | | the Vertex AI stage bodies and the W&B upload | need GCP and a W&B server |
| workflow | `rag_pipeline.py` | 68% | submitting and running the Vertex AI RAG pipeline | compiled in CI (`pipeline.py compile`); run by hand on Vertex AI |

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
  on the recorded cases and by hand in production (GKE).
* The wording Gemini writes for a report summary, and the answers to the four suggested Ask questions: checked by
  hand against Gemini and the knowledge base. CI runs without an LLM key, so it tests that the summary keeps only
  sentences whose citations exist, not how they read.
* Gemini output quality: CI runs without an LLM key, so it tests the fallbacks; answer and extraction quality are
  measured in [AGENT_EVALUATION.md](AGENT_EVALUATION.md) and [src/workflow/RAG_RESULTS.md](../src/workflow/RAG_RESULTS.md).
* Google sign-in: the flow is unit-tested with a stubbed token check; CI runs in demo mode.
