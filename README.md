
# BetterPaws Lite

Single-user, voice + text prototype of BetterPaws (no images, no roles) for a cat with chronic kidney disease,
on Google Cloud (`ac215-project`). Modules: Record & Reconcile agent, evidence-linked visit report (PDF),
RAG "Ask BetterPaws", support groups, local newsletter.

* **[SETUP.md](SETUP.md)**: step by step from creating the GCP VM to running the pipeline on it (and Gemini via Vertex AI)
* **[PIPELINE.md](PIPELINE.md)**: pipeline design, exact run instructions, data versions, RAG design + experiments, evidence
* **[docs/sample_run_vm/](docs/sample_run_vm/)**: logs and outputs of the run on the GCP VM

## Milestone 2 deliverables: where to find them

| Requirement                                           | Where                                                                                                                                                               |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1. Virtual environment: running instance + setup docs | VM screenshot (submitted separately), [SETUP.md](SETUP.md), [docs/sample_run_vm/README.md](docs/sample_run_vm/README.md)                                              |
| 2. Dockerfiles + build instructions                   | `src/<service>/Dockerfile`, [PIPELINE.md §2](PIPELINE.md#2-images-dependencies-and-build)                                                                         |
| 2. `pyproject.toml` (uv) per container              | `src/<service>/pyproject.toml` + `uv.lock`                                                                                                                      |
| 2. `docker-compose.yml`, one command                | [docker-compose.yml](docker-compose.yml): `docker compose up`                                                                                                      |
| 2. Pipeline docs + exact run instructions             | [PIPELINE.md §1–3](PIPELINE.md)                                                                                                                                    |
| 2. Data / version tracking                            | [PIPELINE.md §4](PIPELINE.md#4-data-versioning), [data/VERSIONS.json](data/VERSIONS.json)                                                                            |
| 2. Evidence: logs + sample input → output            | [docs/sample_run_vm/logs/](docs/sample_run_vm/logs/), [case/visit_report.pdf](docs/sample_run_vm/case/visit_report.pdf)                                               |
| 3. RAG: chunking, vectorization, DB integration       | `src/data-processor`, `src/rag-service`, [PIPELINE.md §5](PIPELINE.md#5-rag-pipeline)                                                                           |
| 3. End-to-end retrieval example                       | [docs/sample_run_vm/retrieval/retrieval_examples.md](docs/sample_run_vm/retrieval/retrieval_examples.md), [PIPELINE.md §5](PIPELINE.md#end-to-end-retrieval-example) |
| 5. Mock-up + app skeleton (UI ↔ backend)             | `src/frontend-app` + `src/api-service`, [PIPELINE.md §7](PIPELINE.md#7-app-skeleton-mock-up)                                                                    |

## Quick start

Prerequisites: Docker with Compose v2 (and Git). Nothing else.

```bash
git clone -b milestone2 https://github.com/QianyuFan8/ac215_pawmates.git betterpaws && cd betterpaws
cp .env.example .env                    # the defaults run fully offline (no Google Cloud needed)
docker compose up                       # ONE command: builds the images, runs the whole pipeline, keeps the app up
docker compose ps -a                    # (2nd terminal) 6 jobs Exited (0), 5 services Up
```

| Service                              | Address               |
| ------------------------------------ | --------------------- |
| Web app (frontend-app)               | http://localhost:8080 |
| API (api-service), docs at `/docs` | http://localhost:8000 |
| RAG (rag-service)                    | http://localhost:8002 |
| PostgreSQL                           | localhost:5432        |
| ChromaDB                             | http://localhost:8001 |

Common commands: `docker compose logs -f <service>` · `docker compose down` · `docker compose down -v`
(also deletes the database volumes). Our images use `pull_policy: build`, so `up` always rebuilds them from
the current code. Every job writes its output and log to `artifacts/`.

## Template mapping

The repo follows the course MLOps template: one folder per service under `src/`, each with `Dockerfile`,
`pyproject.toml` (uv), `README.md`, source code and `tests/`.

| Template folder      | Ours                   | Status                                                                                      | Containers (compose services)                              |
| -------------------- | ---------------------- | ------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `api-service/`     | `src/api-service`    | ✅                                                                                          | `api` :8000, `case-ingest` job                         |
| `data-collector/`  | `src/data-collector` | ✅                                                                                          | `data-collector` job                                     |
| `data-processor/`  | `src/data-processor` | ✅                                                                                          | `kb-preprocess`, `kb-embed-load` jobs                  |
| `model-deploy/`    | `src/rag-service`    | ✅ (named for what it serves)                                                               | `rag` :8002, `retrieval-demo`, `retrieval-eval` jobs |
| `frontend-app/`    | `src/frontend-app`   | ✅ (no `pyproject.toml`: nginx + static JS, no Python)                                    | `frontend` :8080                                         |
| `deployment/`      | `src/deployment`     | ✅                                                                                          | `deployment` toolbox (profile `deploy`)                |
| `mcp-service/`     | –                     | not needed yet: no external agent calls our tools in this milestone                         |                                                            |
| `model-training/`  | –                     | not needed: we use pre-trained MiniLM + cross-encoder, no fine-tuning                       |                                                            |
| `ml-workflow/`     | –                     | orchestration is `docker-compose.yml` (`depends_on`) for now; Vertex AI Pipelines later |                                                            |
| PostgreSQL, ChromaDB | official images        | ✅                                                                                          | `postgres` :5432, `chromadb` :8001                     |

## Containers

| Service        | Image                     | Kind          | Role                                                                                         |
| -------------- | ------------------------- | ------------- | -------------------------------------------------------------------------------------------- |
| postgres       | postgres:16-alpine        | store         | messages, events, versions, evidence, reports, groups (Cloud SQL in production)              |
| chromadb       | chromadb/chroma:0.6.3     | store         | vector DB, collection `care_kb`                                                            |
| data-collector | betterpaws-data-collector | job           | sources.csv + pages → validated raw snapshot (`artifacts/raw/kb`)                         |
| kb-preprocess  | betterpaws-data-processor | job           | raw markdown → chunks (snapshot-stamped)                                                    |
| kb-embed-load  | betterpaws-data-processor | job           | chunks → MiniLM embeddings → ChromaDB                                                      |
| retrieval-demo | betterpaws-rag            | job           | example queries → hybrid retrieval + rerank → retrieved context (evidence)                 |
| retrieval-eval | betterpaws-rag            | job           | 32 labelled questions → vector vs BM25 vs hybrid vs rerank metrics                          |
| rag            | betterpaws-rag            | service :8002 | hybrid retrieval (vector + BM25, RRF) + ONNX reranker + cited answer (Gemini, or extractive) |
| case-ingest    | betterpaws-api            | job           | FCKD voice notes → storage → agent → Postgres → visit report PDF                         |
| api            | betterpaws-api            | service :8000 | agent, reports, groups, newsletter; Speech-to-Text + Cloud Storage                           |
| frontend       | betterpaws-frontend       | service :8080 | mobile web UI                                                                                |
| deployment     | betterpaws-deployment     | tool          | gcloud + ssh for VMs and deploys (`docker compose run --rm --service-ports deployment`)    |

Python images use `pyproject.toml` + `uv.lock` (`uv sync --frozen`). Cloud deployment (Cloud Run + Cloud SQL via
GitHub Actions): `src/deployment/setup_gcp.sh` and `.github/workflows/deploy.yml`.

## Screenshots for the milestone (images and containers)

Take these on the VM after `docker compose up -d` (background, so the terminal stays free). The text versions
of 2–4 from our run are in [docs/sample_run_vm/logs/](docs/sample_run_vm/logs/).

1. **VM running**: Console › Compute Engine › VM instances.
2. **Images**: `docker images | grep -E "betterpaws|postgres|chroma"`: the 5 `betterpaws-*`
   images we build (data-collector, data-processor, rag, api, frontend) + postgres:16-alpine + chromadb/chroma:0.6.3.
3. **Containers**: `docker compose ps -a`: 6 jobs `Exited (0)` (data-collector, kb-preprocess,
   kb-embed-load, retrieval-demo, retrieval-eval, case-ingest) and 5 services `Up` (postgres, chromadb, rag, api, frontend).
4. **Pipeline logs**: `artifacts/logs/<job>.log`, or all at once with `docker compose logs --no-color > artifacts/logs/run.log`.
5. **App**: http://localhost:8080 on a laptop running the same `docker compose up`, or on the VM through an SSH
   tunnel ([SETUP.md §7](SETUP.md)): Record, Report and Ask tabs.

## Where data lives

| What                                                                        | Where                                                                                                                                                                                                                        |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Source data (care pages, demo case, labelled questions)                     | git: `knowledge_base/`, `data/observations/`                                                                                                                                                                             |
| Outputs of each run (raw snapshot, chunks, retrieval results, report, logs) | `artifacts/` on the machine (not in git); our VM run is copied to `docs/sample_run_vm/`                                                                                                                                  |
| Database rows, vectors                                                      | Docker volumes `pg-data` (PostgreSQL), `chroma-data` (ChromaDB); `docker compose down -v` deletes them                                                                                                                 |
| Voice notes, report PDFs, KB copies                                         | `STORAGE_BACKEND=local` (default, used in our VM run): Docker volume `local-storage`. `gcs`: private, versioned bucket `gs://ac215-project-betterpaws` (`audio/`, `reports/`, `kb/docs/`, `snapshots/<id>/`) |
| Dataset versions                                                            | `data/VERSIONS.json` (see PIPELINE.md §4)                                                                                                                                                                                 |

Postgres stores only the location + sha256 of each audio file and report, not the file itself.

## Repo layout

```
docker-compose.yml  .env.example  .dockerignore  SETUP.md  PIPELINE.md
.github/workflows/deploy.yml     CI/CD (test -> build -> Cloud Run)
db/init/                         schema + seeded groups
src/                             one folder per service (Dockerfile, pyproject.toml + uv.lock, README.md, tests/)
  data-collector/                        collect.py (validate + snapshot + upload), fetch_full_text.py
  data-processor/                        kb.py (chunking), vectordb.py, pipeline/{chunk, embed_load}.py
  rag-service/                           app.py, retrieval.py (BM25 + RRF + rerank), vectordb.py, pipeline/{retrieve_demo, eval_retrieval}.py
  api-service/                           app/{main, stt, storage, auth, report}.py, agent/, routers/, scripts/seed.py (case-ingest)
  frontend-app/                          nginx template + public/{index.html, app.js, style.css}
  deployment/                            Dockerfile (gcloud), setup_team.sh, add_member.sh, create_vm.sh, ssh_vm.sh, vm_startup.sh, setup_gcp.sh
data/observations/fckd_case01    12 voice notes + gold annotations;  data/VERSIONS.json
knowledge_base/                  docs/*.md (23 sources), sources.csv, eval/retrieval_gold.jsonl
tools/                           data_version.py, evaluate_case.py, asr_wer_eval.py, generate_audio.py, build_gold_case01.py
docs/sample_run_vm/              outputs + logs of `docker compose up` on the GCP VM (milestone evidence)
```

## Notes

* `tools/evaluate_case.py`: the rule-based extractor was written against this case, so 13/13 is a smoke test, not a result.
* Knowledge base files are paraphrased summaries with source URLs; `COLLECT_MODE=full_text` (data-collector) can pull full text locally where each publisher's terms allow.
* The system never diagnoses or gives doses; RAG answers cite sources or say the KB is insufficient.
* LLM: Gemini on Vertex AI with the VM's service account (`LLM_API_KEY=adc`, no API key; our Google Cloud
  org disallows keys). Without it, the agent uses its rule-based extractor and RAG gives extractive answers.
