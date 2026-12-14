# BetterPaws

Voice + text prototype of BetterPaws for cats with chronic conditions, with multiple pets per caregiver and
multiple caregivers per pet, on Google Cloud (`ac215-project-509923`). Caregivers have owner, editor or viewer
roles. People sign in with Google, or try the app as a seeded demo caregiver. Modules: Record & Reconcile agent,
evidence-linked visit report (PDF), RAG "Ask BetterPaws", support groups, local newsletter.

**Live:** https://betterpaws.duckdns.org (Kubernetes on GKE Autopilot), API documentation at
https://betterpaws.duckdns.org/docs. Every merge to `main` is tested, built
and deployed there automatically (documentation-only merges skip the deploy), so the site runs the latest code
on `main`. The older address https://34.110.197.213.sslip.io still works and serves the same deployment.

<a href="https://betterpaws.duckdns.org"><img src="docs/qr_betterpaws.png" width="180" alt="QR code linking to https://betterpaws.duckdns.org"></a>

Scan to open the app on a phone. The QR code ([PNG](docs/qr_betterpaws.png), [SVG](docs/qr_betterpaws.svg) for
print) was made with `uvx --from segno==1.6.6 segno "https://betterpaws.duckdns.org" --error=h --scale=12
--output=docs/qr_betterpaws.png`; it encodes only the URL, with high error correction so it still scans when
printed small or partly covered.

| Guide | What it covers |
|---|---|
| [DEPLOY_K8S.md](DEPLOY_K8S.md) | **Milestone 5 production:** Kubernetes with Pulumi, continuous deployment, migrations, scaling, rollback, cleanup |
| [src/model-training/README.md](src/model-training/README.md) | Scope classifier: training, evaluation, automatic retraining and the deployment gate |
| [docs/TESTING.md](docs/TESTING.md) | What CI runs, coverage, how to run each test suite locally |
| [docs/DESIGN.md](docs/DESIGN.md) | Architecture, data flow, sequence diagrams, API contract, code organization |
| [DEPLOY.md](DEPLOY.md) | Milestone 4 deployment on Cloud Run (still running, see below), monitoring |
| [SETUP.md](SETUP.md) | Creating the GCP VM and running the pipeline on it with Speech-to-Text, Cloud Storage and Gemini |
| [PIPELINE.md](PIPELINE.md) | Data pipeline design, run instructions, data versions, RAG design and experiments |
| [docs/BACKLOG.md](docs/BACKLOG.md) | Milestone 4 production record and remaining improvements |

The web app opens on a sign-in page with two ways in:
* **Sign in with Google** creates your own account with no pets. Add a pet, or join one with a code from its
  owner.
* **Try the demo** offers Rita (owner of Mimi and Pepper), Dan (editor for Pepper), and Mia (viewer for Bramble).
  After signing in, Settings offers the same three accounts. Demo data is shared with every visitor.

See the [privacy policy](https://betterpaws.duckdns.org/privacy.html) and
[terms of service](https://betterpaws.duckdns.org/terms.html).

**The Milestone 4 deployment on Cloud Run is still running** as a fallback: web app
https://bp-frontend-6yhcjibbna-uc.a.run.app, API https://bp-api-6yhcjibbna-uc.a.run.app
([interactive docs](https://bp-api-6yhcjibbna-uc.a.run.app/docs)). It shares the Cloud SQL database with GKE but
is **not** updated by CD: it serves api `ea161b9`, frontend `b4c296d`, rag `63eaf67` and chromadb `6a1bbcb`
(checked 2026-12-13), and its services scale to zero, so the first request after a quiet period takes about 20
seconds longer.

## Milestone 5 deliverables: where to find them

| Requirement | Where |
|---|---|
| App on GCP at a public URL, with a QR code | https://betterpaws.duckdns.org, [QR code](docs/qr_betterpaws.png) at the [top of this README](#betterpaws) |
| GitHub repository: modular code, README with prerequisites, setup, deployment, usage, known issues | This README: [Quick start](#quick-start) (prerequisites and setup), [Usage](#usage), [Deployment](#deployment), [Known issues and limitations](#known-issues-and-limitations), [Repo layout](#repo-layout). One folder per service under `src/`, each with its own Dockerfile, `pyproject.toml` + `uv.lock`, README and tests |
| Kubernetes deployment with Pulumi (GKE Autopilot, HTTPS Ingress, manual scaling) | [DEPLOY_K8S.md](DEPLOY_K8S.md), [`k8s/infra.py`](src/deployment/k8s/infra.py), [`k8s/k8s.sh`](src/deployment/k8s/k8s.sh), tests [`test_k8s_infra.py`](src/deployment/tests/test_k8s_infra.py); scaling demo [output](docs/k8s/), screenshots [workloads](docs/screenshots/26_k8s_workloads.png), [api 3 pods](docs/screenshots/25_k8s_api_3_pods.png) |
| CI/CD: every PR and push runs lint, unit, integration and e2e tests; every merge to main is built and deployed to GKE, signing in with Workload Identity Federation (no JSON key) | [DEPLOY_K8S.md → Continuous deployment](DEPLOY_K8S.md#continuous-deployment), [`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`setup_cd.sh`](src/deployment/k8s/setup_cd.sh), [docs/TESTING.md](docs/TESTING.md) |
| Test coverage of at least 70% in every Python container, enforced in CI | `[tool.coverage]` in each `src/<service>/pyproject.toml`; [docs/TESTING.md](docs/TESTING.md) |
| ML workflow: automatic retraining on new data, a deployment gate, versioned models, deployed by CD | [`src/model-training/README.md` → Automatic retraining](src/model-training/README.md#automatic-retraining-milestone-5), [`gate.py`](src/model-training/gate.py), [`publish_model.sh`](src/model-training/publish_model.sh), job `retrain` in [`ci.yml`](.github/workflows/ci.yml); [Vertex AI pipeline](#vertex-ai-ml-pipeline) for training in the cloud by hand |
| Production monitoring of the GKE deployment: uptime, readiness, alerts, dashboard, logs | [Monitoring](#monitoring), [`setup_monitoring.py`](src/deployment/setup_monitoring.py), tests [`test_monitoring.py`](src/deployment/tests/test_monitoring.py) |

## Milestone 4 deliverables: where to find them

| Requirement | Where |
|---|---|
| Design document: user flow, solution and technical architecture, data flow, sequence diagrams, API contract, code organization | [docs/DESIGN.md](docs/DESIGN.md) |
| APIs and frontend: containerized together, local URLs, setup and usage | [Quick start](#quick-start) (frontend http://localhost:8080, API http://localhost:8000, docs at `/docs`), [Containers](#containers), [API](#api), per-service READMEs in `src/<service>/README.md`; [desktop screenshots of the app talking to the API](#screenshots), including loading and error states |
| CI (build, lint, unit, integration, e2e on every PR and every push to main, results on the run page), coverage of at least 70% in every Python container, test documentation | [docs/TESTING.md](docs/TESTING.md), [`.github/workflows/ci.yml`](.github/workflows/ci.yml); lint is ruff (Flake8's pycodestyle + pyflakes rules) and ESLint |
| Automated tests for the APIs and the frontend: unit and end-to-end | API: `src/api-service/tests/`, `src/rag-service/tests/`; frontend unit: [`src/frontend-app/tests/unit/`](src/frontend-app/tests/unit/lib.test.js); end-to-end: [`src/frontend-app/e2e/`](src/frontend-app/e2e/app.spec.js) |
| Checks before every commit (pre-commit: YAML/JSON, private keys, large files, ruff, ESLint, frontend unit tests) | [`.pre-commit-config.yaml`](.pre-commit-config.yaml); install once with `pip install pre-commit && pre-commit install` |
| Deployed scope classifier: the trained model running in production | [The deployed scope classifier](#the-deployed-scope-classifier), [docs/DESIGN.md §7a](docs/DESIGN.md#7a-scope-classifier-at-runtime), [production state and verification](DEPLOY.md#production-state-last-verified-2026-12-03) |

## Milestone 3 deliverables: where to find them

| Requirement | Where |
|---|---|
| Cloud Run deployment (scripts, step-by-step) | [DEPLOY.md](DEPLOY.md), [`setup_gcp.sh`](src/deployment/setup_gcp.sh), [`deploy_cloudrun.sh`](src/deployment/deploy_cloudrun.sh); screenshots [services](docs/screenshots/09_cloudrun_services.png), [jobs](docs/screenshots/10_cloudrun_jobs.png), [revisions](docs/screenshots/11_cloudrun_revisions.png) |
| Deployment configuration + how to redeploy | [DEPLOY.md → Configuration reference](DEPLOY.md#configuration-reference), [→ Redeploy after a change](DEPLOY.md#redeploy-after-a-change), [summary below](#deployment) |
| Production monitoring: what is monitored, how to access logs and dashboards | [Monitoring below](#monitoring), [DEPLOY.md → Monitoring](DEPLOY.md#monitoring), [`setup_monitoring.py`](src/deployment/setup_monitoring.py); screenshots [dashboard](docs/screenshots/17_monitoring_dashboard.png), [alerts](docs/screenshots/18_monitoring_alerts.png), [uptime](docs/screenshots/19_monitoring_uptime.png), [structured logs](docs/screenshots/20_logs_structured.png) |
| Working API + documentation + tests | [API section below](#api), live [`/docs`](https://bp-api-6yhcjibbna-uc.a.run.app/docs), [API tests](#api-tests) (endpoint tests in CI, integration tests against Cloud Run); [curl against Cloud Run](docs/screenshots/16_cloud_curl.png) |
| Advanced training and experiment tracking | [Training below](#scope-classifier-training), [`src/model-training/README.md`](src/model-training/README.md), [final evaluation](src/model-training/FINAL_EVALUATION.md), [W&B final run](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/1hbpsmjt), W&B runs of the Vertex AI training: [train](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/tub9nvhl), [evaluate](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/8fpikt43) |
| Vertex AI ML workflow | [Pipeline below](#vertex-ai-ml-pipeline), [`src/workflow/README.md`](src/workflow/README.md), [successful run](src/workflow/RESULTS.md), [committed run artifacts](src/workflow/runs/scope-20261113-190508/), [W&B train step](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/tub9nvhl), [W&B evaluate step](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/8fpikt43) |
| RAG pipeline on Vertex AI (preprocessing, indexing, retrieval evaluation) | [RAG pipeline below](#vertex-ai-rag-data-pipeline), [screenshot](docs/screenshots/24_vertex_rag_pipeline.png), [`src/workflow/rag_pipeline.py`](src/workflow/rag_pipeline.py), [`run_rag_pipeline.sh`](src/workflow/run_rag_pipeline.sh), [successful run](src/workflow/RAG_RESULTS.md), [committed run artifacts](src/workflow/runs/rag-20261113-190041/) |
| Record & Reconcile agent evaluated on 13 cases | [docs/AGENT_EVALUATION.md](docs/AGENT_EVALUATION.md) (`python tools/evaluate_agent.py`), backlog [docs/BACKLOG_AGENT.md](docs/BACKLOG_AGENT.md) |
| Changes since Milestone 2 | [below](#changes-since-milestone-2) |

## Milestone 2 deliverables: where to find them

| Requirement | Where |
|---|---|
| 1. Virtual environment: running instance + setup docs | [VM screenshot](docs/screenshots/01_vm_instances.png), [SETUP.md](SETUP.md), [docs/sample_run_vm/README.md](docs/sample_run_vm/README.md) |
| 2. Dockerfiles + build instructions | `src/<service>/Dockerfile`, [PIPELINE.md §2](PIPELINE.md#2-images-dependencies-and-build) |
| 2. `pyproject.toml` (uv) per container | `src/<service>/pyproject.toml` + `uv.lock` |
| 2. `docker-compose.yml`, one command | [docker-compose.yml](docker-compose.yml): `docker compose up` |
| 2. Pipeline docs + exact run instructions | [PIPELINE.md §1–3](PIPELINE.md) |
| 2. Data / version tracking | [PIPELINE.md §4](PIPELINE.md#4-data-versioning), [data/VERSIONS.json](data/VERSIONS.json) |
| 2. Evidence: logs + sample input → output | [containers](docs/screenshots/02_docker_compose_ps.png), [images](docs/screenshots/03_docker_images.png), [docs/sample_run_vm/logs/](docs/sample_run_vm/logs/), [case/visit_report.pdf](docs/sample_run_vm/case/visit_report.pdf) |
| 3. RAG: chunking, vectorization, DB integration | `src/data-processor`, `src/rag-service`, [PIPELINE.md §5](PIPELINE.md#5-rag-pipeline) |
| 3. End-to-end retrieval example | [docs/sample_run_vm/retrieval/retrieval_examples.md](docs/sample_run_vm/retrieval/retrieval_examples.md), [PIPELINE.md §5](PIPELINE.md#end-to-end-retrieval-example) |
| 5. Mock-up + app skeleton (UI ↔ backend) | [mock-up](docs/screenshots/mockup.png), [app screenshots](#screenshots), `src/frontend-app` + `src/api-service`, [PIPELINE.md §7](PIPELINE.md#7-app-skeleton-mock-up) |

## Quick start

Prerequisites: Docker with Compose v2 (and Git). Nothing else.

```bash
git clone https://github.com/QianyuFan8/ac215_pawmates.git betterpaws && cd betterpaws
docker compose up                       # ONE command: builds the images, runs the whole pipeline, keeps the app up
docker compose ps -a                    # (2nd terminal) 7 jobs Exited (0), 5 services Up
```

No configuration is needed: without a `.env` file everything runs offline (local storage, typed notes and
the recorded cases' transcripts, extractive answers instead of Gemini). To turn on Gemini, Speech-to-Text or Cloud
Storage, copy `.env.example` to `.env` and fill in the keys ([SETUP.md](SETUP.md)).

| Service | Address |
|---|---|
| Web app (frontend-app) | http://localhost:8080 |
| API (api-service), docs at `/docs` | http://localhost:8000 |
| RAG (rag-service) | http://localhost:8002 |
| PostgreSQL | localhost:5432 |
| ChromaDB | http://localhost:8001 |

Common commands: `docker compose logs -f <service>` · `docker compose down` · `docker compose down -v`
(also deletes the database volumes). Our images use `pull_policy: build`, so `up` always rebuilds them from
the current code. Every job writes its output and log to `artifacts/`.

The default seed (`SEED_CASE=case01+case11+case12+case13`) loads the demo pets and caregivers
(4 pets, 9 people): Rita owns Mimi and Pepper (Dan editor, Sam an expired pet sitter), Leo owns Bramble (Ana
editor, Mia viewer) and Kenji owns Juniper (Bea an expired pet sitter, Omar viewer). Use the web app's user
switcher to try their roles. Dataset details and how to select other cases are in
[data/observations/README.md](data/observations/README.md).

## Usage

### The live app

Open https://betterpaws.duckdns.org and choose **Try the demo** (or sign in with Google). The tabs work as in
the local walk-through below, with Gemini answers and speech-to-text turned on. Demo data is shared, so other
visitors' notes may appear.

The API is served under the same address at `/api/*`:

```bash
B=https://betterpaws.duckdns.org
curl -s $B/api/auth/config                                              # public: which sign-in methods are on
curl -s -c demo.jar -X POST $B/api/auth/demo -H 'Content-Type: application/json' -d '{"user_id": "u_rita"}'
curl -s -b demo.jar $B/api/me                                           # Rita and her pets
curl -s -b demo.jar -X POST $B/api/ask -H 'Content-Type: application/json' \
  -d '{"pet_id": "p_mimi", "question": "How can I get my cat with kidney disease to drink more water?"}'
```

### Phones, tablets and desktops

One app adapts to the screen, from the same pages and the same state (resizing keeps the open screen, the pet and
the conversation):

| Width | Navigation | Layout |
|---|---|---|
| Phone, under 768px | bottom tab bar | the original mobile design, unchanged (pixel-compared against the pre-responsive version) |
| Tablet, 768-1023px | icon rail on the left | one wider column |
| Desktop, 1024px and up | sidebar with the wordmark, the signed-in caregiver and Settings | Home as a dashboard, Record beside its confirmations (the recorder stays in view while it fits on screen), Report with the dates on one line, Ask in a readable column with four suggested questions when a conversation is empty |

On wide screens the sign-in page is a product page (introduction, demo and Google sign-in, the four features),
short sheets open as centred dialogs, and full-height views (Saved records, Manage Access, Conversations) open as a
panel on the right. The layouts are checked at 390, 768, 1024, 1280, 1440 and 1920 px by
[`e2e/responsive.spec.js`](src/frontend-app/e2e/responsive.spec.js).

### Visit reports: numbered evidence

A report cites the caregiver notes behind each line as numbers - `[1, 2]` - not as internal ids. The numbers are
assigned once per report, in the order the report first cites each note (summary, then observations, then open
items); the same note keeps its number everywhere, in the app, the preview and the PDF, whose Evidence section lists
each numbered note with its author, time and the caregiver's own words. In the app every number opens the note; in
the PDF it jumps to the Evidence entry. Open items say what they wait for ("Vomiting (hairball) is waiting for a
caregiver to confirm it", or the caregiver's question), and the summary describes what was *recorded*: a period
with no notes is reported as "nothing recorded", never as "no symptoms".

More endpoints and examples are in [API](#api). Every endpoint can also be tried from the browser in the
interactive documentation: https://betterpaws.duckdns.org/docs.

### The local app

Open http://localhost:8080. Locally there is no sign-in: you start as Rita, with her
pet Mimi. Both switches live in the **Settings** panel, which opens from the button in the top right of the
header:

* **Signed in as** changes which caregiver you are. Roles differ, so the app changes with them - Mia, for
  example, can only view, and the Record tab becomes read-only for her.
* **Pet** changes which animal you are looking at. When the current caregiver has two or more pets, a second
  pet switcher also appears in the header of the Record and Report tabs, so you can swap without reopening
  Settings.

Then:

1. **Record**: type a note such as `She vomited a hairball this morning` and tap Send (voice needs
   `STT_BACKEND=google`). The agent shows what it understood and waits for your Confirm before it changes the timeline.
2. **Report**: pick a date range and tap Preview, then Export PDF for the vet.
3. **Ask**: ask a care question such as `How can I get my cat with kidney disease to drink more water?`. Offline you get an extractive
   answer with numbered sources; with an LLM key, a Gemini answer. Dosing or emergency questions get a referral.
4. **Groups**: support groups and, on its second tab, the local Newsletter.


### Retraining the scope classifier with new data

Change the labelled questions in `data/scope/` (or the training code in `src/model-training/`) and open a PR.
CI retrains the model, runs the gate and shows the verdict on the run page. After the merge, a model that passes
is stored as a new version in `gs://ac215-project-509923-models` and the deployment switches rag to it. Details
and rollback: [src/model-training/README.md → Automatic retraining](src/model-training/README.md#automatic-retraining-milestone-5).

### Running the tests

Each container's tests run with `uv run pytest` in its folder; CI runs them all, plus the database integration
tests and the browser end-to-end tests. Commands for each suite: [docs/TESTING.md](docs/TESTING.md).

## Changes since Milestone 2

**Production deployment (Cloud Run, Milestones 3-4 - historical; production moved to GKE in Milestone 5)**
* All four services run on Cloud Run: `bp-frontend` and `bp-api` are public, `bp-rag` and `bp-chromadb` are private and
  accept only Google ID tokens from the one service allowed to call them. The ChromaDB image includes the
  **32-document, 223-chunk** knowledge base (`kb-3f6ea74b4d7f`), so every new instance starts with its vectors.
  A Cloud Run job seeds the demo cases; `bp-kb-load` remains available for manual reloads. PostgreSQL moved to
  **Cloud SQL** (password only in Secret Manager).
* Deployed by hand like the course tutorial, with two scripts and a step-by-step guide ([DEPLOY.md](DEPLOY.md)). Each
  service runs as its own service account with only the roles it needs, and no JSON key exists anywhere. The
  GitHub Actions deploy job was removed; `ci.yml` keeps the tests.

**Production monitoring**
* Structured JSON logs (`app/obs.py`) with one event per Ask, note, agent decision, speech-to-text call, report,
  Gemini fallback and server error.
* 6 log-based metrics, 3 uptime checks, 6 alert policies (each with a runbook), and the dashboard
  "BetterPaws production" are deployed, verified through the Cloud APIs on 2026-11-13. All are managed by one
  idempotent script, so the monitoring setup lives in this repo.

**Data and domain**
* **13 observation cases** instead of 1 (`data/observations/case01`–`case13`): ten single-caregiver voice-note
  cases (`case01`–`case10`) and three cases with typed notes from several caregivers (`case11`–`case13`).
  The first ten cover different fictional cats, owners, cities and chronic conditions (CKD, hyperthyroidism,
  hypertension + CKD, PKD, osteoarthritis, megacolon, dental disease, bladder stones, anemia, IBD), with gold
  annotations and Kokoro TTS audio in a different voice per owner. The three new cases add 40 typed notes
  covering corroboration, corrections and contradictions across caregivers, plus temporary access. All cases
  have gold annotations and are validated by `tools/validate_case.py --all` in CI
  ([dataset details](data/observations/README.md)).
* **Sign in with Google** (`AUTH_MODE=google`): Google ID token → signed HttpOnly session cookie; the first
  sign-in creates the account. The seeded caregivers remain available through a demo sign-in.
* **Multiple pets and caregivers**: owner, editor and viewer roles, invitations and temporary access; demo user
  switching (`AUTH_MODE=demo`). Notes and report evidence identify their authors. The agent assigns conflicts
  to the relevant caregivers, checks for stale proposals, and uses a per-pet database lock when deciding and
  applying changes. The default seed loads `case01+case11+case12+case13` (4 pets, 9 caregivers).
* **Condition packs** (`src/api-service/app/conditions/`): which event types and attributes a pet can have now
  comes from its conditions (common types + one JSON pack per condition). The Gemini extraction prompt, the
  keyword fallback and the report sections all read the same packs.
* **Visit report summary**: a sentence with the pet's sex, the observation period and per-type counts, plus a
  Gemini paragraph on patterns over the period. Its citations are checked, and it is left out on any error
  (`REPORT_SUMMARY=counts+llm`).
* **Speech-to-text evaluation** (`tools/asr_wer_eval.py`): WER and key-term recall (pet name, drugs, tests) per case
  and per voice, with numbers normalized ("nine point eight" = 9.8). Run it on the VM with Google Speech-to-Text
  ([SETUP.md](SETUP.md)).

**Model training and evaluation**
* Added a five-class RAG scope classifier for `dosing`, `diagnosis`, `treatment_change`, `emergency` and
  `in_scope`. Logistic regression is trained on existing `all-MiniLM-L6-v2` sentence embeddings, with
  reproducible data splits, model artifacts and experiment tracking in W&B.
* Compared the existing keyword rules, the trained model and a hybrid guard. On the held-out 149-question
  challenge set, restricted-question recall was **0.209** for rules, **0.896** for the selected model and
  **0.904** for hybrid. The model was selected using validation data before the challenge results were read.
  The challenge set uses deliberately difficult phrasing and the synthetic labels remain provisional.
  At Milestone 3 this training did **not** replace the deployed rule-based guard. It does now: see
  [the deployed scope classifier](#the-deployed-scope-classifier) below.

**Automated ML workflow (Vertex AI)**
* Added a three-component Vertex AI Pipeline for dataset preparation, model training and evaluation, using
  the same training implementation as the local run. The CPU-only pipeline succeeded in `us-central1` on
  project `ac215-project-509923` (`scope-20261113-190508`, 11 min 28 s).
  The compiled pipeline, metrics and model artifact are saved under
  [`src/workflow/runs/scope-20261113-190508/`](src/workflow/runs/scope-20261113-190508/).

**API tests**: endpoint tests for every main route run in CI, and integration tests run against the deployed
API ([API tests](#api-tests)).

**Found in production and fixed** (each with a regression test)
* **Ask latency, ~10.6 s → ~3 s when warm.** Per-stage timings showed two costs: Gemini's thinking phase (6.5 s)
  and reranking on 1 CPU (3 s). Fixed with `LLM_REASONING_EFFORT=minimal` (same answers) and 2 CPUs.
* **Cold start of bp-rag, 257 s → 8 s.** The model warm-up ran in a background thread, which Cloud Run starves of
  CPU outside requests. It now runs during startup (`RAG_WARMUP=sync`, startup CPU boost). bp-api now waits 40 s
  for bp-rag instead of 25 s, which covers a full cold start.
* **Answers skipped reranking during warm-up** (a race: the reranker was marked loaded before it was). It is now
  loaded under a lock.
* **False conflict**: Gemini split "finished her whole breakfast and most of her dinner" into two facts, and the
  agent compared the second with the first. Facts from one note are no longer compared with each other.
  `SEED_RESET=1` replays a case after such a fix.
* **Newsletter came back empty on Cloud Run** and the empty result was cached for 6 hours. Feeds now follow
  redirects, a failed feed is logged with its HTTP status and URL, and empty results are not cached.
* Noisy ChromaDB telemetry ERROR lines that would have tripped the error alert are silenced. Pending cards show
  one tag instead of "conflict conflict".

## The deployed scope classifier

Since `63eaf67` the trained classifier runs in production, inside `bp-rag`, in the same process that answers
questions. There is no separate classifier service and no Vertex AI inference endpoint, so it adds no
standing cost: it is 384 coefficients per class loaded from a JSON file at startup, reusing the sentence
embeddings the service already computes.

The guard is hybrid, and the rules are a floor. The model may only **add** a refusal, never remove one, so
deploying it cannot make the service answer something the rules would have refused. An `emergency` from the
rules short-circuits before any embedding is computed.

Verified live on 2026-12-03 (full record in [DEPLOY.md](DEPLOY.md#classifier-verification-in-production)):

| question | rules alone | production |
|---|---|---|
| signs of arthritis pain in older cats | `None` | `None` — answered with citations |
| what dose of gabapentin to give | `dosing` | `dosing` — refuses the dose |
| "is it okay to skip her pain medication today since she seems completely fine?" | `None` | **`treatment_change`** |
| collapsed and not breathing well | `emergency` | `emergency` — referral, no retrieval |

The third row is what the model buys: the rules return `None`, so that refusal exists only because the
classifier is deployed. Inference costs 0.12–0.14 ms and the embedding it needs 50–125 ms, against a
3.3–3.9 s answer.

If the artifact is missing or will not load, `bp-rag` is configured with `SCOPE_REQUIRED=1` and **fails
closed**: `/answer` returns 503 rather than screening questions with the rules alone and saying nothing.
`/health` and `/stats` report the loaded artifact id, the mode and whether the service is degraded.

## Scope classifier training

The RAG scope classifier is trained separately from the production service. It uses MiniLM sentence embeddings
and a five-class logistic regression model. The validation set is used for model and threshold selection; the
`challenge` and `gold` sets were evaluated once after selection. The original keyword guard remains active
in production. Implementation and full metrics are in
[`src/model-training/`](src/model-training/) and
[`FINAL_EVALUATION.md`](src/model-training/FINAL_EVALUATION.md).

**Reproduce the training run** from the repository root with Python 3.11 and `uv`:

```bash
cd src/model-training
WANDB_MODE=offline uv run python train.py
```

The command rebuilds the embeddings when needed, trains the classifier, evaluates rules, model and hybrid on
validation data, and writes `results.json` and `scope_model.json` to `artifacts/scope-classifier/`.
The saved reference artifacts are in [`trained/`](src/model-training/trained/). To reproduce the final
held-out evaluation, use `WANDB_MODE=offline uv run python train.py --final`; `--final` also scores
`challenge` and `gold` and should not be used for additional model selection. Dataset creation, validation
and review procedures are documented in [`data/scope/README.md`](data/scope/README.md) and
[`data/scope/GOVERNANCE.md`](data/scope/GOVERNANCE.md).

**Experiment tracking.** W&B project `betterpaws-scope-classifier` contains the
[validation run `crmzrdj1`](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/crmzrdj1)
and [final run `1hbpsmjt`](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/1hbpsmjt).
Both runs record hyperparameters, dataset versions, metrics and result files. The serverless training on
Vertex AI is tracked in the same project, one run per pipeline step, grouped as `scope-20261113-190508`:
[train step `tub9nvhl`](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/tub9nvhl) (hyperparameters, selection metrics, the trained `scope_model.json`) and
[evaluate step `8fpikt43`](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/8fpikt43) (rules vs model vs hybrid on val, latency on the Vertex machine,
`results.json`, `metrics.json`, `scope_model.json`). A new tracked run is recorded
offline and then uploaded with [`wandb_sync.py`](src/model-training/wandb_sync.py). Do not rely on online mode
or on the stock `wandb sync`: the current W&B server breaks run creation in every wandb version, and the stock
CLI reports success while uploading nothing
([why](src/model-training/FINAL_EVALUATION.md#syncing-an-offline-run-and-why-wandb-sync-lies)):

```bash
cd src/model-training
WANDB_MODE=offline uv run python train.py
uv run wandb login
uv run python wandb_sync.py --entity <entity> --project betterpaws-scope-classifier wandb/offline-run-*
```

**Multi-GPU / distributed training: not applicable.** The model is a logistic regression over frozen
384-dimensional MiniLM embeddings of ~810 questions. Training takes about a second on one CPU, so there is
nothing to distribute; the Vertex AI pipeline below deliberately requests no accelerator.

## Vertex AI ML Pipeline

The workflow consists of `prepare-data` (validate the dataset and produce embeddings), `train-model`
(run the same classifier sweep) and `evaluate` (compare all three guards and save metrics).
It uses Vertex AI Pipelines with containerized components and a CPU-only configuration. The
[successful run `scope-20261113-190508`](src/workflow/RESULTS.md) ran in `us-central1` on
`ac215-project-509923`, the same project as the Cloud Run services, with its own bucket
`ac215-project-509923-vertex`. Its two training steps are
logged in W&B: [train](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/tub9nvhl) and [evaluate](https://wandb.ai/xutx-lavinia2003-harvard-university/betterpaws-scope-classifier/runs/8fpikt43).

**Reproduce a cloud run** from the repository root with `gcloud`, `uv`, access to a GCP project and the
appropriate Vertex AI, Artifact Registry, Cloud Build and Storage permissions:

```bash
gcloud auth login
bash src/workflow/run_pipeline.sh all       # PROJECT_ID defaults to ac215-project-509923
```

`setup` needs a project owner once; after that `build` needs `roles/cloudbuild.builds.editor` and
`roles/serviceusage.serviceUsageConsumer`, and `submit` needs `roles/aiplatform.user`. Without Cloud Build, the
image can be built locally and pushed instead ([details](src/workflow/README.md#reproducing-a-cloud-run)).

`all` prepares cloud resources, builds the training image, compiles the pipeline and submits a run, waiting
for completion. Individual steps can be run independently:

```bash
bash src/workflow/run_pipeline.sh compile    # local pipeline YAML compilation
bash src/workflow/run_pipeline.sh submit     # submit and wait for a Vertex AI run
bash src/workflow/run_pipeline.sh status     # inspect recent runs
bash src/workflow/run_pipeline.sh fetch      # retrieve the latest output artifacts
```

For local testing of the containerized components, run
`bash src/workflow/run_pipeline.sh local`. The [workflow guide](src/workflow/README.md) describes project
configuration, service account permissions, and reproducibility. The completed run's
[compiled template, metrics and model](src/workflow/runs/scope-20261113-190508/) are committed as evidence.

## Vertex AI RAG data pipeline

The existing RAG pipeline — the same jobs `docker compose up` runs — as a four-step Vertex AI Pipeline. It
does not train anything: it rebuilds the retrieval index from the care library and checks that retrieval
still works.

```
collect     data-collector  collect.py               validate sources.csv + 32 curated pages, fix the snapshot id
preprocess  data-processor  pipeline.chunk           section-aware chunks, checked against that snapshot id
index       data-processor  pipeline.embed_load      MiniLM embeddings into a Chroma index, shipped as an artifact
evaluate    rag             pipeline.retrieve_demo   example queries, end to end
                            pipeline.eval_retrieval  vector | bm25 | hybrid | rerank on 42 labelled questions
                            pipeline.eval_scope      the rule guard on 24 labelled questions
                            retrieval gate           fails the run if rerank Hit@4 < 0.9 or MRR@20 < 0.75
```

Each step runs a service image unchanged, with its existing entrypoint; the pipeline definition
([`src/workflow/rag_pipeline.py`](src/workflow/rag_pipeline.py)) only moves artifacts between steps. The index
is an embedded Chroma database passed from `index` to `evaluate` as a file, so evaluation scores exactly the
index the run built. The pipeline publishes nothing: production ChromaDB and the data bucket are untouched.

```bash
bash src/workflow/run_rag_pipeline.sh local   # build the three images, run the four steps with docker
bash src/workflow/run_rag_pipeline.sh all     # build, push, compile, submit to Vertex AI and wait
bash src/workflow/run_rag_pipeline.sh fetch   # download the latest run's evaluation
```

The library contains **32 documents, 223 chunks and 42 retrieval questions**, snapshot `kb-3f6ea74b4d7f`
(see [`data/VERSIONS.json`](data/VERSIONS.json)).

**Completed pipeline:** [`rag-20261113-190041`](src/workflow/RAG_RESULTS.md) — SUCCEEDED in 12 min 41 s on
`ac215-project-509923`, all four steps completed and the retrieval gate passed. Run-specific metrics,
compiled template and outputs:
[`src/workflow/runs/rag-20261113-190041/`](src/workflow/runs/rag-20261113-190041/).

Project setup (`bash src/workflow/run_pipeline.sh setup`) is shared with the training pipeline. Details:
[`src/workflow/README.md`](src/workflow/README.md#the-rag-data-pipeline).

## API

FastAPI service `api`. In production (GKE) every `/api/*` path, `/docs` and `/openapi.json` are served at
**https://betterpaws.duckdns.org**; `/health` and `/redoc` are not routed there. Locally the base URL is `http://localhost:8000`, and on the
Cloud Run fallback **https://bp-api-6yhcjibbna-uc.a.run.app**. Interactive documentation, generated from the code,
where every endpoint can be tried from the browser: **`/docs`** (Swagger UI) and **`/redoc`**; the schema is at
`/openapi.json`. Requests and responses are JSON. The examples below were run against Cloud Run; on GKE the same
`/api/*` calls work unchanged.

**Who is calling, which pet.** One person can care for many pets, and each pet has many caregivers with a role
(`db/init/003_multi_caregiver.sql`, `app/access.py`): **viewer** reads the record, **editor** also records notes,
answers the agent and builds reports, **owner** also invites and manages caregivers (exactly one per pet).
Who the caller is depends on `AUTH_MODE` (`app/signin.py`, `db/init/004_signin.sql`):
* `google` (production): **Sign in with Google**. The browser gets a Google ID token and the API checks it:
  signature, audience = our OAuth client, expiry, verified email. The API then sets its own `bp_session`
  cookie, which is HMAC-signed, HttpOnly, Secure, SameSite=Lax and lasts 14 days.
  * A Google account (its stable `sub`) maps to one user, created at the first sign-in with no pets. The person
    adds a pet, or joins one with the code its owner gives them.
  * The sign-in page also offers the seeded demo caregivers. Demo sign-in accepts only `is_demo` users, never a
    real account.
  * `X-User-Id` and `bp_user` are ignored; no session means 401.
* `demo` (local default): the caller is the `X-User-Id` header, else the `bp_user` cookie set by the web app's
  user switcher, else `DEMO_USER_ID` (`u_rita`).

Pet data lives under `/api/pets/{pet_id}/...`; a pet you do
not care for is a 404, a role that is too low a 403. A temporary caregiver's access ends at `valid_until`.
A pending item is answered by the caregiver who wrote the note (or its `assignees`) or the owner; if someone
changed the event since the proposal was made, applying it is a 409 (discarding still works).

**The agent with several caregivers** (`app/agent/reconcile.py`, `pipeline.py`):

* The same episode reported by a second caregiver is a **duplicate**: their note is added to the existing event as
  evidence, and the visit report says _(reported by Dan and Rita)_.
* Nobody silently overwrites someone else's observation. A correction ("actually it was twice") or a contradiction
  of a value another caregiver reported becomes a **conflict assigned to them**, with both names in the question:
  _"Rita logged vomiting on Nov 10 with count = 1; Dan says 2. Which is right, or should it be marked uncertain?"_
  Correcting your own report is still a plain correction. A value belongs to whoever stated it last.
* Decide + apply run under a per-pet Postgres advisory lock, so two caregivers reporting at the same moment
  cannot both create the episode, and one pending item cannot be applied twice (the second tap is a 409).
* Confirming a "new" proposal re-checks the history: if someone logged the episode while it waited, the note joins
  their event instead (`redecided_from: "new"`).
* A note that names another pet the caregiver records for, and not the selected one ("Oliver threw up" while Mimi
  is selected), is saved but held (`status: "wrong_pet"`) until they pick the pet.
* Speech-to-Text gets the caller's pet names and conditions as phrase hints.

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | liveness + whether Gemini is configured. Touches nothing external, so it stays fast |
| GET | `/health/ready` | readiness: Cloud SQL reachable **and** every migration this code needs applied. 503 with the missing filenames when not |
| GET | `/api/me` | the caller and every pet they care for, with their role |
| GET | `/api/auth/config` | public: the sign-in mode, the Google client id, whether demo sign-in is offered |
| POST | `/api/auth/google` | `{credential}` = Google ID token → session cookie; the first sign-in creates the account |
| POST | `/api/auth/demo` | `{user_id}` of a seeded demo caregiver → session cookie (`AUTH_MODE=google`, `DEMO_LOGIN=1`) |
| POST | `/api/auth/logout` | delete the session cookie |
| GET | `/api/demo/users` | identities for the demo user switcher: everyone under `AUTH_MODE=demo`, only the seeded demo caregivers under `google`. Public |
| GET | `/api/conditions` | conditions a pet can be given (one per condition pack) |
| POST | `/api/pets` | add a pet; the caller becomes its owner |
| GET | `/api/pets/{pet_id}` | the pet (conditions, care plan), baseline measurements, your role, its caregivers (viewer) |
| GET, PATCH, DELETE | `/api/pets/{pet_id}/caregivers[/{user_id}]` | list (viewer); change role / relation / end date (owner); remove (owner) or leave (self) |
| POST, GET, DELETE | `/api/pets/{pet_id}/invites[/{invite_id}]` | one-time invite code for an editor or viewer, optionally temporary (owner) |
| POST | `/api/invites/accept` | join a pet with a code |
| POST | `/api/pets/{pet_id}/observations/text` | a typed note → Record & Reconcile agent → decision for each fact (editor) |
| POST | `/api/pets/{pet_id}/observations/audio` | a voice note (multipart `file`) → Cloud Storage → Speech-to-Text → agent (editor) |
| POST, GET, DELETE | `/api/pets/{pet_id}/photos[/{image_id}]` | stage a photo (EXIF stripped, resized), fetch it or its `?size=thumb`, remove an unsent one; sent with a note via `photo_ids` |
| POST, DELETE | `/api/pets/{pet_id}/photo` | the pet's profile photo; without one the app draws an avatar from the name and species (editor) |
| GET | `/api/pets/{pet_id}/pending` | questions and confirmations, with who wrote the note and `can_resolve` for the caller |
| POST | `/api/pets/{pet_id}/pending/{pending_id}` | answer one: `confirm`, `discard`, `keep_existing`, `use_new`, `mark_uncertain` |
| GET | `/api/pets/{pet_id}/timeline` | confirmed events, newest first, each with the notes and authors it came from (`limit`, `offset`) |
| GET | `/api/pets/{pet_id}/events/{event_id}/versions` | how an event changed over time, which note and which caregiver changed it |
| GET | `/api/pets/{pet_id}/messages`, `.../messages/{id}`, `.../messages/{id}/audio` | notes, one note, its audio |
| POST | `/api/pets/{pet_id}/messages/{id}/process` | run the agent on a held (`wrong_pet`) note, here or moved to `to_pet_id` (its author) |
| POST | `/api/pets/{pet_id}/reports` | visit report for a date range: summary + itemized observations with evidence, PDF (editor) |
| GET | `/api/pets/{pet_id}/reports/{report_id}.pdf` | download the PDF |
| POST | `/api/ask` | Ask BetterPaws: cited answer from the curated knowledge base (bp-rag → Gemini) |
| GET | `/api/groups`, `/api/groups/recommended` | support groups (search), recommended for the conditions of all the caller's pets |
| POST | `/api/groups/{id}/join`, `/leave`, `/messages` | join, leave, post |
| GET | `/api/groups/{id}/messages` | a group's messages |
| GET | `/api/newsletter` | local pet news by ZIP code and radius (`zip`, `radius` = 5, 10, 25 miles) |

**Examples** (responses shortened; `/health`, sign-in and `/api/ask` are real outputs of the deployed API).
Everything except `/health`, `/api/auth/*`, `/api/demo/users`, `/api/conditions` and `/docs` needs a signed-in
caller. With curl, sign in as a demo caregiver and keep the session cookie in a cookie jar (`-c` saves it, `-b`
sends it):

```bash
API=https://betterpaws.duckdns.org        # production (GKE)
curl -s $API/health
curl -s $API/api/me                     # {"detail": "sign in first"} (401)
curl -s -c rita.jar -X POST $API/api/auth/demo -H 'Content-Type: application/json' -d '{"user_id": "u_rita"}'
curl -s -b rita.jar $API/api/me         # Rita and her pets (Mimi, Pepper), each with her role
```
```json
{"ok": true, "llm": "configured"}
```

Locally (`docker compose`, `AUTH_MODE=demo`) there is no sign-in: send `-H 'X-User-Id: u_rita'` instead of `-b rita.jar`.

Ask a care question. The answer cites the passages it used; `timings` shows where the time went (ms):

```bash
curl -s -b rita.jar -X POST $API/api/ask -H 'Content-Type: application/json' \
  -d '{"question": "How can I get my cat to drink more water?"}'
```
```json
{
  "answer": "To encourage your cat to drink more, you can try offering different types of water ... [1]. Serve liquids at room temperature, and try adding water to your cat's meals [2]. ...",
  "citations": [
    {"n": 1, "title": "How to encourage your cat to drink", "publisher": "International Cat Care",
     "url": "https://icatcare.org/articles/how-to-encourage-your-cat-to-drink", "section": "Types of water",
     "score": 0.706, "rerank": 5.8, "chunk_id": "icatcare_hydration::004"},
    {"n": 2, "...": "..."}
  ],
  "sufficient": true, "scope": null, "generator": "google/gemini-3.5-flash", "latency_ms": 3035,
  "timings": {"vector_ms": 135, "bm25_ms": 96, "rerank_ms": 1377, "llm_ms": 1363, "total_ms": 3035}
}
```

The guard refuses doses, diagnoses and treatment changes (`scope`), and emergencies go straight to the vet:

```bash
curl -s -b rita.jar -X POST $API/api/ask -H 'Content-Type: application/json' -d '{"question": "How much gabapentin should I give my cat?"}'
```
```json
{"answer": "I can't give medication doses - please ask your veterinarian. Here is general information that may help: ...",
 "sufficient": true, "scope": "dosing", "...": "..."}
```

Record a note. The agent decides how each fact relates to the history and asks back when it can't tell:

```bash
curl -s -b rita.jar -X POST $API/api/pets/p_mimi/observations/text -H 'Content-Type: application/json' \
  -d '{"text": "She threw up the other day."}'
```
```json
{"transcript": "She threw up the other day.", "message_id": "msg_1a2b3c4d", "status": "needs_clarification",
 "items": [{"decision": "clarify", "reason": ["ambiguous_time"], "question": "Which day did this happen?", "pending_id": 2}]}
```

Answer the question with a reply note (`{"text": "Monday evening", "reply_to": "msg_1a2b3c4d"}`), or resolve a pending
item directly: `curl -s -b rita.jar -X POST $API/api/pets/p_mimi/pending/2 -H 'Content-Type: application/json' -d '{"choice": "discard"}'`.

Share the pet: the owner creates a code, the partner signs in and joins with it:

```bash
curl -s -b rita.jar -X POST $API/api/pets/p_mimi/invites -H 'Content-Type: application/json' -d '{"role": "editor", "relation": "partner"}'
#  {"invite_id": "inv_...", "code": "SEDU-RXBD", "role": "editor", "expires_at": "..."}
curl -s -c dan.jar -X POST $API/api/auth/demo -H 'Content-Type: application/json' -d '{"user_id": "u_dan"}'
curl -s -b dan.jar -X POST $API/api/invites/accept -H 'Content-Type: application/json' -d '{"code": "SEDU-RXBD"}'
```

Make a visit report for a period and download the PDF:

```bash
curl -s -b rita.jar -X POST $API/api/pets/p_mimi/reports -H 'Content-Type: application/json' -d '{"start": "2026-09-21", "end": "2026-10-01"}'
#  {"report_id": "rp_40823477", "markdown": "...", "evidence": {...}, "pdf_key": "reports/pets/p_mimi/rp_40823477.pdf"}
curl -s -b rita.jar -o report.pdf $API/api/pets/p_mimi/reports/rp_40823477.pdf
```

Errors use FastAPI's `{"detail": "..."}` with a status code: 401 (not signed in), 403 (your role on the pet is too
low), 404 (unknown id, or a pet you do not care for), 422 (invalid body, with the field),
502 (Speech-to-Text failed: type the note instead), 503/504 (the knowledge base service is unavailable or slow).

`bp-rag` (private) has its own API: `POST /answer`, `GET /health`, `GET /stats`. On GKE it is a cluster-internal
service that only `api` reaches (on the historical Cloud Run deployment, only bp-api could call it).

### API tests

| Tests | What they check | Run |
|---|---|---|
| Endpoint tests, [`tests/test_api.py`](src/api-service/tests/test_api.py) (+ `test_messages.py`, `test_obs.py`, `test_access.py`, `test_signin.py`) | the real FastAPI app and routes with the database, bp-rag and the agent stubbed: responses, status codes (401, 403, 404, 422, 503, 504), roles, sign-in and session cookies, the chat log row, the monitoring events | in CI on every push |
| Integration tests, [`tests/integration/test_live_api.py`](src/api-service/tests/integration/test_live_api.py) | the **deployed** API end to end: health, sign-in (signs in as the demo owner; 401 without a session), Cloud SQL profile and timeline, a cited Gemini answer with reranking, dose and emergency refusals, 422/404, `/docs` | against Cloud Run, below |
| Unit tests (agent, report, conditions, storage, newsletter; rag-service: retrieval, scope guard, answers) | the logic behind the endpoints | in CI on every push |

```bash
cd src/api-service
uv run pytest                                   # unit + endpoint tests (integration tests are skipped without API_URL)
API_URL=https://bp-api-6yhcjibbna-uc.a.run.app uv run pytest tests/integration/test_live_api.py -v    # Milestone 4: 17 passed against Cloud Run (historical)
```

The integration tests only read, apart from one chat-log row per Ask, so they are safe to run against production.

## Deployment

Production runs on **GKE Autopilot** in `us-central1` (project `ac215-project-509923`), described as code in a
Pulumi program ([`src/deployment/k8s/infra.py`](src/deployment/k8s/infra.py)). The full guide is
[DEPLOY_K8S.md](DEPLOY_K8S.md).

```
Internet ─► Ingress (static IP, Google-managed HTTPS certificates for betterpaws.duckdns.org and <ip>.sslip.io)
              ├─ /api/*, /docs, /openapi.json ─► api   FastAPI + Cloud SQL Auth Proxy sidecar ─► Cloud SQL betterpaws-pg
              └─ /*     ─► frontend  nginx with the web app
             api ─► rag (scope classifier + retrieval + Gemini) ─► chromadb (knowledge base built into the image)
```

| Piece | How |
|---|---|
| Cluster, Ingress, Deployments, Services, NetworkPolicies, Secrets | Pulumi (Python), state in a versioned GCS bucket, secrets encrypted with Cloud KMS |
| Identity | Workload Identity for the pods; Workload Identity Federation for GitHub Actions. No JSON keys anywhere |
| Database | Shared Cloud SQL; a schema-check Job runs before each api update and stops the rollout if the database is behind |
| Rollouts | One extra pod at a time, none removed until the new one has been ready for 90 s behind the load balancer |
| Scope classifier | rag downloads the approved model version from GCS and checks its sha256 |

**Prerequisites:** Docker and a Google account with Owner on the project. Everything else (gcloud, Pulumi,
kubectl) is inside the deployment container. The first deployment by hand, following
[DEPLOY_K8S.md](DEPLOY_K8S.md) steps 1-3:

```bash
bash src/deployment/deploy_cloudrun.sh build                 # on the team VM: build and push the images, tagged with the commit
docker compose --profile deploy run --rm deployment          # a shell in the deployment container
gcloud auth login && gcloud auth application-default login   # inside it: gcloud, and credentials for Pulumi
bash src/deployment/k8s/k8s.sh setup                         # once: APIs, Pulumi state bucket, KMS key, stack
bash src/deployment/k8s/k8s.sh preview                       # what would change
bash src/deployment/k8s/k8s.sh up                            # create or update everything (pulumi up)
bash src/deployment/k8s/k8s.sh smoke                         # check the public URL
bash src/deployment/k8s/setup_cd.sh                          # once: Workload Identity Federation for GitHub Actions
```

**Redeploy:** merge to `main`. The `deploy` job in [`ci.yml`](.github/workflows/ci.yml) waits for every test job
and the retrain job, builds the images tagged with the commit, runs `pulumi up` and a smoke test against the
public URL. By hand, the same is `k8s.sh up`. Rollback, scaling and cleanup:
[DEPLOY_K8S.md](DEPLOY_K8S.md#rollback).

```bash
bash src/deployment/k8s/k8s.sh status                        # pods, services, ingress, certificate
bash src/deployment/k8s/k8s.sh scale api 3                   # manual scaling
```

### Cloud Run (Milestone 4)

The Milestone 4 deployment, deployed by hand with two scripts and still running as a fallback. It is not
updated by CD. The full guide is [DEPLOY.md](DEPLOY.md).

| Service / job | Image | Access | Size |
|---|---|---|---|
| `bp-frontend` | nginx + static app; forwards `/api/` to bp-api | public | 1 CPU, 256 MiB, 0–2 instances |
| `bp-api` | FastAPI; Cloud SQL (unix socket), Cloud Storage, Speech-to-Text, Gemini | public | 1 CPU, 1 GiB, 0–3 instances |
| `bp-rag` | hybrid retrieval + ONNX reranker + Gemini | private (only bp-api) | 2 CPU + startup boost, 2 GiB, 0–2 instances |
| `bp-chromadb` | ChromaDB 0.6.3 with collection `care_kb` built into the image (`src/chromadb/Dockerfile`) | private (only bp-rag) | 1 CPU, 1 GiB, 1 instance |
| `betterpaws-seed` (`bp-kb-load`: manual KB reload only) | jobs: schema + demo case | – | – |

All settings (CPU, memory, instances, timeouts, service accounts, environment variables, the database secret) are
flags in [`deploy_cloudrun.sh`](src/deployment/deploy_cloudrun.sh). They are listed in
[DEPLOY.md → Configuration reference](DEPLOY.md#configuration-reference), and nothing is changed by hand in the
console.

```bash
bash src/deployment/setup_gcp.sh                    # once: APIs, registry, bucket, Cloud SQL, secret, service accounts
bash src/deployment/deploy_cloudrun.sh first        # first deploy: build, push, deploy everything, seed, smoke test
python3 src/deployment/setup_monitoring.py          # once: metrics, uptime checks, alerts, dashboard
```

**Redeploy** after a change: commit and push, `git pull` on the VM, then build and deploy only what changed. Each
deploy is a new revision tagged with the git commit; rolling back sends traffic to an earlier one
([DEPLOY.md → Redeploy](DEPLOY.md#redeploy-after-a-change)).

```bash
bash src/deployment/deploy_cloudrun.sh build api frontend   # api-service / frontend changes
bash src/deployment/deploy_cloudrun.sh build rag            # rag-service changes
bash src/deployment/deploy_cloudrun.sh build chroma rag     # knowledge base changes: bake the new index, deploy, refresh RAG
bash src/deployment/deploy_cloudrun.sh smoke                # check /health, /api/me, /api/ask
```

## Monitoring

Production monitoring is code: [`setup_monitoring.py`](src/deployment/setup_monitoring.py) creates or updates
everything below for the GKE deployment, and is safe to run again
([DEPLOY_K8S.md → Monitoring](DEPLOY_K8S.md#monitoring)).

```bash
python3 src/deployment/setup_monitoring.py                     # after k8s.sh up; add --email you@example.com for alert emails
python3 src/deployment/setup_monitoring.py --host <new name>   # after moving to a domain name: re-points the uptime checks
```

| What is monitored | How | Where to look |
|---|---|---|
| Every Ask (end-to-end time, time per stage: retrieval, rerank, Gemini), every note and agent decision, speech-to-text, reports, Gemini fallbacks, server errors | structured JSON logs from the pods in **Cloud Logging**, one event per line (`jsonPayload.event`) | Logs Explorer, e.g. `resource.type="k8s_container" AND jsonPayload.event="ask"` |
| Ask latency (p50/p95), Gemini and rerank time, agent decisions by type, Gemini fallbacks, error lines | 6 log-based metrics, counted only from the services' own structured lines | dashboard "BetterPaws production" |
| API requests by response class and latency; running containers, CPU and memory per service; Cloud SQL CPU | load balancer, GKE and Cloud SQL built-in metrics | same dashboard |
| The API and the web app are up | uptime checks on `/health` and `/` of the public address, every 5 min from several regions; the API checks also require the API's response body | Monitoring → Uptime checks |
| Cloud SQL is reachable and the schema matches the deployed code | uptime check on `/health/ready`, which returns 503 when either fails | Monitoring → Uptime checks; alert "database or schema unavailable" |
| Service down, database or schema unavailable, API 5xx errors, slow answers (p95 > 15 s), Gemini failing, error bursts, pods restarting | 7 alert policies, each with a runbook | Monitoring → Alerting |

Alerts open incidents in the console; emails go out only if the script was run with `--email`. The live API tests
and `python tools/check_live_kb.py` check end-to-end answers and the knowledge base.

```bash
gcloud logging read 'resource.type="k8s_container" AND jsonPayload.event="ask"' --limit 10 --format='value(jsonPayload.message)'   # recent Ask timings
gcloud logging read 'resource.type="k8s_container" AND resource.labels.namespace_name="betterpaws" AND jsonPayload.service:"bp-" AND severity>=ERROR' --limit 20   # app errors
```

Console: [dashboard](https://console.cloud.google.com/monitoring/dashboards?project=ac215-project-509923),
[alerts](https://console.cloud.google.com/monitoring/alerting?project=ac215-project-509923),
[logs](https://console.cloud.google.com/logs/query?project=ac215-project-509923).

Until Milestone 5 the same script monitored the Cloud Run deployment
([DEPLOY.md → Monitoring](DEPLOY.md#monitoring), screenshots under Milestone 3 below).

## Containers

| Service | Image | Kind | Role |
|---|---|---|---|
| postgres | postgres:16-alpine | store | messages, events, versions, evidence, reports, groups (Cloud SQL in production) |
| chromadb | chromadb/chroma:0.6.3 | store | vector DB, collection `care_kb` |
| data-collector | betterpaws-data-collector | job | sources.csv + pages → validated raw snapshot (`artifacts/raw/kb`) |
| kb-preprocess | betterpaws-data-processor | job | raw markdown → chunks (snapshot-stamped) |
| kb-embed-load | betterpaws-data-processor | job | chunks → MiniLM embeddings → ChromaDB |
| retrieval-demo | betterpaws-rag | job | example queries → hybrid retrieval + rerank → retrieved context (evidence) |
| retrieval-eval | betterpaws-rag | job | 42 labelled questions → vector vs BM25 vs hybrid vs rerank metrics |
| scope-eval | betterpaws-rag | job | 24 labelled questions → does the guard refuse dosing / diagnosis / emergencies, and only those? |
| rag | betterpaws-rag | service :8002 | hybrid retrieval (vector + BM25, RRF) + ONNX reranker + cited answer (Gemini, or extractive) |
| case-ingest | betterpaws-api | job | FCKD voice notes → storage → agent → Postgres → visit report PDF |
| api | betterpaws-api | service :8000 | agent, reports, groups, newsletter; Speech-to-Text + Cloud Storage |
| frontend | betterpaws-frontend | service :8080 | mobile web UI |
| deployment | betterpaws-deployment | tool | gcloud + ssh for VMs and deploys (`docker compose run --rm --service-ports deployment`) |

Python images use `pyproject.toml` + `uv.lock` (`uv sync --frozen`). The same images run on GKE in production, and
on the Cloud Run fallback ([Deployment](#deployment)).

## Screenshots

Files in [docs/screenshots/](docs/screenshots/). Every screenshot from Milestones 1-4 is kept, so each
milestone can still be checked against the evidence submitted for it.

**Read them by date, not as a picture of production today.** The Milestone 5 Kubernetes screenshots are
[`25_k8s_api_3_pods.png`](docs/screenshots/25_k8s_api_3_pods.png) (manual scaling to 3 api pods) and
[`26_k8s_workloads.png`](docs/screenshots/26_k8s_workloads.png) (the workloads in the cluster). The `m4_*`
images and the Milestone 4 evidence below record the Cloud Run deployment. Everything filed under Milestone 1-3 is a historical record of that milestone: in
particular the Cloud Run screenshots under "Milestone 3: Cloud Run" show the revisions and images that were
live then (`api:b79f1c2`, `rag:6a1bbcb`, `frontend:4f4001b`), not the Milestone 4 revisions now serving the
URLs above. The current deployment is recorded in
[DEPLOY.md](DEPLOY.md#production-state-last-verified-2026-12-03).

**Milestone 4: the frontend talking to the API end to end, on a desktop browser.** Taken from the local stack
(`docker compose up`, http://localhost:8080), offline mode: no Gemini, so Ask gives an extractive answer.

| Home | Record | Ask: loading |
|:---:|:---:|:---:|
| <img src="docs/screenshots/m4_01_home.png" width="280" alt="Home"> | <img src="docs/screenshots/m4_02_record.png" width="280" alt="Record"> | <img src="docs/screenshots/m4_03_ask_loading.png" width="280" alt="Ask loading"> |
| pet, caregivers, timeline | typed note → agent's decision, waiting for Confirm | loading state while the API works |
| **Ask: answer** | **Ask: error** | **Report** |
| <img src="docs/screenshots/m4_04_ask_answer.png" width="280" alt="Ask answer"> | <img src="docs/screenshots/m4_05_ask_error.png" width="280" alt="Ask error"> | <img src="docs/screenshots/m4_06_report.png" width="280" alt="Report"> |
| answer with `[1]`–`[3]` citations and sources | error state (RAG service returns 503) | visit report citing the notes |

### Milestone 4: classifier and deployment evidence

The trained scope classifier runs in production inside `bp-rag`, in process - no separate service and no
Vertex AI inference endpoint. The evidence below was taken from the live deployment of `63eaf67` on
2026-12-03 and is reproducible with the commands in
[DEPLOY.md](DEPLOY.md#classifier-verification-in-production).

**The classifier changes decisions.** Four questions through `POST /api/ask`, one per path through the guard:

| Question | Regex rules alone | Live production |
|---|---|---|
| signs of arthritis pain in older cats | `None` | `None` - answered, with citations |
| what dose of gabapentin to give | `dosing` | `dosing` - refuses the dose |
| *"is it okay to skip her pain medication today since she seems completely fine?"* | `None` | **`treatment_change`** |
| collapsed and not breathing well | `emergency` | `emergency` - referral, no retrieval |

The third row is the one that matters: the rules return `None`, so that refusal exists only because the model
is deployed. Its log line reads `source=model model_label=treatment_change confidence=0.882`.

**Service state.** `/stats` on the live `bp-rag` reports artifact `model:b650f055-7d6c7e42`, 384 features,
`mode=hybrid`, `strategy=full`, `tau=0.0`, `required=true`, `degraded=false`, loaded from
`/srv/scope/scope_model.json`. Startup logs `scope_classifier_init outcome=ready`. Model inference measures
0.12-0.14 ms and its embedding 50-125 ms, against a 3.3-3.9 s end-to-end answer.

**Privacy.** `scope_decision` log events carry labels, confidences and timings only - no question text. This
was checked against the live logs for the deploy window.

**Tests and coverage.** Validated counts, and what they exclude, are in
[docs/TESTING.md](docs/TESTING.md#validated-test-counts): 582 passed / 63 skipped, api-service 65.94% and
rag-service 73.96% coverage against a 50% gate. Since Milestone 5 every Python container must reach 70%; the
current numbers are in [docs/TESTING.md](docs/TESTING.md#coverage).

| The refusal, in the deployed web app | The decision, in Cloud Logging |
|:---:|:---:|
| <img src="docs/screenshots/m4_07_scope_classifier.png" width="300" alt="Ask BetterPaws refusing to advise on skipping a dose"> | <img src="docs/screenshots/m4_08_scope_logs.png" width="430" alt="scope_decision log entry"> |
| Production answering *"Is it okay to skip her pain medication today since she seems completely fine?"* - it declines to advise on changing treatment, then still gives the general information with a citation (`Sources (1)`). The regex rules return `None` for this question, so the refusal comes from the model alone. | The matching `scope_decision` event for a question of this kind: `scope=treatment_change`, `source=model`, `confidence=0.882`, `strategy=full`, `artifact=model:b650f055-7d6c7e42`, `infer_ms=0.334`, `embed_ms=40.97`, `segments=0`. The question text itself is not logged. |

Those two images are from different moments, so their timings differ: the logged sample above measures
`infer_ms=0.334`, while the four-question run recorded in
[DEPLOY.md](DEPLOY.md#classifier-verification-in-production) measured 0.12-0.14 ms. Both are sub-millisecond
and both are dwarfed by the embedding and the answer itself.

Cloud Run evidence for the same deployment is in
[DEPLOY.md](DEPLOY.md#production-state-last-verified-2026-12-03); CI and coverage evidence is in
[docs/TESTING.md](docs/TESTING.md#validated-test-counts).

**Milestone 3: Cloud Run**

| Services | Jobs | Revisions (image = git commit) | Logs |
|---|---|---|---|
| <img src="docs/screenshots/09_cloudrun_services.png" width="220"> | <img src="docs/screenshots/10_cloudrun_jobs.png" width="220"> | <img src="docs/screenshots/11_cloudrun_revisions.png" width="220"> | <img src="docs/screenshots/12_cloudrun_rag_logs.png" width="220"> |

| Web app on Cloud Run: Record | Ask | Report | API with curl |
|---|---|---|---|
| <img src="docs/screenshots/13_cloud_app_record.png" width="220"> | <img src="docs/screenshots/14_cloud_app_ask.png" width="220"> | <img src="docs/screenshots/15_cloud_app_report.png" width="220"> | <img src="docs/screenshots/16_cloud_curl.png" width="220"> |

**Milestone 3: monitoring**

| Dashboard "BetterPaws production" | Alert policies | Uptime checks | Structured log (`jsonPayload.event="ask"`) |
|---|---|---|---|
| <img src="docs/screenshots/17_monitoring_dashboard.png" width="220"> | <img src="docs/screenshots/18_monitoring_alerts.png" width="220"> | <img src="docs/screenshots/19_monitoring_uptime.png" width="220"> | <img src="docs/screenshots/20_logs_structured.png" width="220"> |

**Milestone 3: model training and ML workflow**

| W&B final training run (`1hbpsmjt`) | Vertex AI Pipeline (`scope-20261113-190508`, SUCCEEDED) | W&B run of that Vertex AI training (evaluate step, `8fpikt43`) |
|---|---|---|
| <img src="docs/screenshots/21_wandb_training.png" width="300"> | <img src="docs/screenshots/22_vertex_pipeline.png" width="300"> | <img src="docs/screenshots/23_wandb_vertex_runs.png" width="300"> |

| Vertex AI RAG data pipeline (`rag-20261113-190041`, SUCCEEDED, 4/4 steps) |
|---|
| <img src="docs/screenshots/24_vertex_rag_pipeline.png" width="300"> |

**Milestone 2.** The first three are from the GCP VM run (`docker compose up -d`).

**VM, containers, images**

| VM running (Compute Engine) | `docker compose ps -a`: 7 jobs `Exited (0)`, 5 services `Up` | `docker images`: 5 built + 2 official |
|---|---|---|
| <img src="docs/screenshots/01_vm_instances.png" width="300"> | <img src="docs/screenshots/02_docker_compose_ps.png" width="300"> | <img src="docs/screenshots/03_docker_images.png" width="300"> |

**App skeleton: every screen calls the real back end**

| Record → agent asks back | Report with evidence citations | Ask: cited RAG answer | Groups: recommendations | Newsletter: local news |
|---|---|---|---|---|
| <img src="docs/screenshots/04_app_record.png" width="160"> | <img src="docs/screenshots/05_app_report.png" width="160"> | <img src="docs/screenshots/06_app_ask.png" width="160"> | <img src="docs/screenshots/07_app_groups.png" width="160"> | <img src="docs/screenshots/08_app_newsletter.png" width="160"> |
| "She threw up the other day" → *Which day did this happen?* | `[m01][m03][m08]` link each line to voice notes | answer with `[1]`–`[3]` + sources | scored by the pet's conditions | by ZIP code |

**Mock-up (Milestone 1 design)**: [docs/screenshots/mockup.png](docs/screenshots/mockup.png). What changed since then: [PIPELINE.md §7](PIPELINE.md#7-app-skeleton-mock-up).

<img src="docs/screenshots/mockup.png" width="900">

## Where data lives

| What | Where |
|---|---|
| Source data (care pages, demo case, labelled questions) | git: `knowledge_base/`, `data/observations/`, `data/scope/` |
| Outputs of each run (raw snapshot, chunks, retrieval results, report, logs) | `artifacts/` on the machine (not in git); our VM run is copied to `docs/sample_run_vm/` |
| Database rows, vectors | Docker volumes `pg-data` (PostgreSQL), `chroma-data` (ChromaDB); `docker compose down -v` deletes them |
| Voice notes, report PDFs, KB copies | `STORAGE_BACKEND=gcs` (used in our VM run): private, versioned bucket `gs://ac215-project-509923-betterpaws` (`audio/`, `reports/`, `kb/docs/`, `snapshots/<id>/`). `local` (offline fallback): Docker volume `local-storage` |
| Dataset versions | `data/VERSIONS.json` (see PIPELINE.md §4) |

Postgres stores only the location + sha256 of each audio file and report, not the file itself.

## Known issues and limitations

**Deployment**
* **Migrations are not run by CD.** A schema-check Job stops a rollout when the database is behind, and a person
  applies the migration with `k8s.sh migrate` ([DEPLOY_K8S.md](DEPLOY_K8S.md#database-migrations-are-deliberate)).
* **One replica per service.** Autopilot restarts failed pods, but there is no autoscaler; scaling is manual.
* **ChromaDB has no persistent storage.** The knowledge base is built into the `chroma` image, so changing it
  means rebuilding that image.

**Models and data**
* **Synthetic, provisional labels.** The scope classifier is trained on 643 generated questions whose labels are
  provisional until reviewed ([data/scope/README.md](data/scope/README.md)), so its scores measure agreement with
  those labels. Production keeps the regex rules as a floor under the model.
* **Retraining covers only the scope classifier.** Gemini is used through Vertex AI, not trained by us. The gate
  checks validation data only; the held-out `challenge` and `gold` sets are scored by hand, once, for a report.
* **Agent evaluation is small.** The Record & Reconcile agent is evaluated on 13 cases
  ([docs/AGENT_EVALUATION.md](docs/AGENT_EVALUATION.md)). `tools/evaluate_case.py`'s rule-based extractor was
  written against `case01`, so its 13/13 is a smoke test, not an independent result.

**App**
* **Demo data is shared.** Everyone who chooses Try the demo writes to the same pets, as the same seeded
  caregivers. Notes, confirmations and conversations from one visitor show up for the next, and the owner and
  caregiver actions are real: a visitor signed in as Rita can change Dan's role or remove him from Pepper, and a
  caregiver can leave a pet. Nothing restores the demo households automatically (`k8s.sh seed` is for a fresh
  database only), so a disrupted demo has to be repaired by hand. A guard for the seeded demo pets is not
  implemented.
* **Not medical advice.** The system never diagnoses or gives doses; it refers dosing, diagnosis, treatment-change
  and emergency questions to a vet, and answers others only from the curated knowledge base, with citations.

Open work is tracked in [docs/BACKLOG.md](docs/BACKLOG.md).

## Repo layout

```
docker-compose.yml  .env.example  .dockerignore  SETUP.md  PIPELINE.md  DEPLOY.md  DEPLOY_K8S.md
.github/workflows/ci.yml         CI on every PR and push to main: lint, unit tests + coverage gate, DB integration, e2e,
                                 scope-classifier retrain + gate; then CD to GKE on main
ruff.toml                        Python lint rules (CI and local)
.pre-commit-config.yaml          checks before every commit: file checks, private keys, ruff, ESLint, frontend unit tests
docs/DESIGN.md  docs/TESTING.md  M4 design document, test documentation
db/init/                         schema + seeded groups
src/                             one folder per service (Dockerfile, pyproject.toml + uv.lock, README.md, tests/)
  data-collector/                        collect.py (validate + snapshot + upload), fetch_full_text.py
  data-processor/                        kb.py (chunking), vectordb.py, pipeline/{chunk, embed_load}.py
  rag-service/                           app.py, retrieval.py (BM25 + RRF + rerank), vectordb.py, pipeline/{retrieve_demo, eval_retrieval}.py
  api-service/                           app/{main, stt, storage, auth, report, obs}.py, agent/, conditions/ (packs), routers/, scripts/seed.py
  frontend-app/                          nginx template + public/{index.html, app.js, lib.js, style.css}; tests/unit/ (node:test), e2e/ (Playwright), eslint config
  deployment/                            Dockerfile (gcloud, Pulumi, kubectl), VM scripts, setup_monitoring.py (GKE); Cloud Run: setup_gcp.sh, deploy_cloudrun.sh
    k8s/                                 GKE: infra.py (Pulumi program), k8s.sh (setup, up, migrate, scale, smoke), setup_cd.sh
  model-training/                        scope classifier: train.py, stages.py (the Vertex steps), scope_model.py, gate.py, publish_model.sh
  workflow/                              Vertex AI Pipelines: pipeline.py (training), rag_pipeline.py (RAG data), run scripts
data/scope/                      scope classifier dataset (train, val, challenge; gold is knowledge_base/eval/scope_gold.jsonl), GOVERNANCE.md
data/observations/case01..case13   13 cases: 10 voice-note + 3 multi-caregiver text cases, gold annotations; data/VERSIONS.json
knowledge_base/                  docs/*.md (32 sources), sources.csv, eval/retrieval_gold.jsonl
tools/                           ci_summary.py, data_version.py, evaluate_case.py, asr_wer_eval.py, generate_audio.py, build_gold.py, validate_case.py
docs/sample_run_vm/              outputs + logs of `docker compose up` on the GCP VM (milestone evidence)
```

## Notes

* Knowledge base files are paraphrased summaries with source URLs; `COLLECT_MODE=full_text` (data-collector) can pull full text locally where each publisher's terms allow.
* LLM: Gemini on Vertex AI with the VM's service account (`LLM_API_KEY=adc`, no API key; our Google Cloud
  org disallows keys). Without it, the agent uses its rule-based extractor and RAG gives extractive answers.
