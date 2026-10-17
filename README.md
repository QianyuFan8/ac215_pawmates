# BetterPaws Lite

Single-user, voice + text prototype of BetterPaws (no images, no roles) for a cat with chronic kidney disease,
on Google Cloud (`ac215-project`). Modules: Record & Reconcile agent, evidence-linked visit report (PDF),
RAG "Ask BetterPaws", support groups, local newsletter.

* **[SETUP.md](SETUP.md)**: team VMs on Google Cloud (one per person), shared bucket and registry, how teammates get the containers
* **[PIPELINE.md](PIPELINE.md)**: pipeline design, exact run instructions, data versions, RAG retrieval example, evidence checklist

## Quick start

Prerequisites: Docker with Compose v2 (and Git). Nothing else.

```bash
git clone <repo> && cd betterpaws
cp .env.example .env                    # optional; the defaults run fully offline
docker compose up                       # ONE command: builds the images, runs the whole pipeline, keeps the app up
docker compose ps -a                    # (2nd terminal) 6 jobs Exited (0), 5 services Up
```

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

## Template mapping

The repo follows the course MLOps template: one folder per service under `src/`, each with `Dockerfile`,
`pyproject.toml` (uv), `README.md`, source code and `tests/`.

| Template folder | Ours | Status | Containers (compose services) |
|---|---|---|---|
| `api-service/` | `src/api-service` | ✅ | `api` :8000, `case-ingest` job |
| `data-collector/` | `src/data-collector` | ✅ | `data-collector` job |
| `data-processor/` | `src/data-processor` | ✅ | `kb-preprocess`, `kb-embed-load` jobs |
| `model-deploy/` | `src/rag-service` | ✅ (named for what it serves) | `rag` :8002, `retrieval-demo`, `retrieval-eval` jobs |
| `frontend-app/` | `src/frontend-app` | ✅ (no `pyproject.toml`: nginx + static JS, no Python) | `frontend` :8080 |
| `deployment/` | `src/deployment` | ✅ | `deployment` toolbox (profile `deploy`) |
| `mcp-service/` | – | not needed yet: no external agent calls our tools in this milestone | |
| `model-training/` | – | not needed: we use pre-trained MiniLM + cross-encoder, no fine-tuning | |
| `ml-workflow/` | – | orchestration is `docker-compose.yml` (`depends_on`) for now; Vertex AI Pipelines later | |
| PostgreSQL, ChromaDB | official images | ✅ | `postgres` :5432, `chromadb` :8001 |

## Containers

| Service | Image | Kind | Role |
|---|---|---|---|
| postgres | postgres:16-alpine | store | messages, events, versions, evidence, reports, groups (Cloud SQL in production) |
| chromadb | chromadb/chroma:0.6.3 | store | vector DB, collection `care_kb` |
| data-collector | betterpaws-data-collector | job | sources.csv + pages → validated raw snapshot (`artifacts/raw/kb`) |
| kb-preprocess | betterpaws-data-processor | job | raw markdown → chunks (snapshot-stamped) |
| kb-embed-load | betterpaws-data-processor | job | chunks → MiniLM embeddings → ChromaDB |
| retrieval-demo | betterpaws-rag | job | example queries → hybrid retrieval + rerank → retrieved context (evidence) |
| retrieval-eval | betterpaws-rag | job | 32 labelled questions → vector vs BM25 vs hybrid vs rerank metrics |
| rag | betterpaws-rag | service :8002 | hybrid retrieval (vector + BM25, RRF) + ONNX reranker + cited answers |
| case-ingest | betterpaws-api | job | FCKD voice notes → storage → agent → Postgres → visit report PDF |
| api | betterpaws-api | service :8000 | agent, reports, groups, newsletter; Speech-to-Text + Cloud Storage |
| frontend | betterpaws-frontend | service :8080 | mobile web UI |
| deployment | betterpaws-deployment | tool | gcloud + ssh for VMs and deploys (`docker compose run --rm --service-ports deployment`) |

Python images use `pyproject.toml` + `uv.lock` (`uv sync --frozen`). Cloud deployment (Cloud Run + Cloud SQL via
GitHub Actions): `src/deployment/setup_gcp.sh` and `.github/workflows/deploy.yml`.

## Screenshots for the milestone (images and containers)

Take these on your VM after `docker compose up -d` (background, so the terminal stays free):

1. **VMs running**: Console › Compute Engine › VM instances, or `gcloud compute instances list` in the deployment container.
2. **Images**: `docker images | grep -E "betterpaws|postgres|chroma"`: the 5 `betterpaws-*`
   images we build (data-collector, data-processor, rag, api, frontend) + postgres:16-alpine + chromadb/chroma:0.6.3.
3. **Containers**: `docker compose ps -a`: 6 jobs `Exited (0)` (data-collector, kb-preprocess,
   kb-embed-load, retrieval-demo, retrieval-eval, case-ingest) and 5 services `Up` (postgres, chromadb, rag, api, frontend).
4. **Pipeline logs**: `artifacts/logs/<job>.log`, or all at once with `docker compose logs --no-color > artifacts/logs/run.log`.
5. **App**: http://localhost:8080 through `bash src/deployment/ssh_vm.sh <name>`: Record, Report and Ask tabs.

## Where data lives

One private, versioned bucket `gs://ac215-project-betterpaws` (or a local Docker volume with `STORAGE_BACKEND=local`):
`audio/pets/{pet}/{yyyy}/{mm}/{msg}.wav` raw voice notes · `reports/pets/{pet}/{id}.pdf` · `kb/docs/*.md`
original care files · `snapshots/<snapshot-id>/` frozen datasets. Postgres keeps bucket + key + sha256 per audio file.
Dataset versions: `data/VERSIONS.json` (see PIPELINE.md §4).

## Repo layout

```
docker-compose.yml  docker-compose.laptop.yml  .env.example  .dockerignore  SETUP.md  PIPELINE.md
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
docs/sample_run_local/           outputs + logs of a real local `docker compose up --build` run
```

## Notes

* `tools/evaluate_case.py`: the rule-based extractor was written against this case, so 13/13 is a smoke test, not a result.
* Knowledge base files are paraphrased summaries with source URLs; ``COLLECT_MODE=full_text` (data-collector) can pull full text locally where each publisher's terms allow.
* The system never diagnoses or gives doses; RAG answers cite sources or say the KB is insufficient.
