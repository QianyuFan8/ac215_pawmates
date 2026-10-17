# BetterPaws Lite: containerized pipeline (Milestone 2)

**One command:** `docker compose up`. It builds 5 images (one per `src/` service),
pulls 2 official images for the data stores, runs 6 pipeline jobs in order, and leaves 3 app services running.
Every job writes its outputs and a log to `./artifacts/`. A 6th image, `deployment`, is a gcloud toolbox that
`up` does not start (profile `deploy`).

## 1. Pipeline at a glance

```
knowledge_base/sources.csv + docs/*.md                     data/observations/fckd_case01 (12 WAV + gold, case-…)
        │                                                            │
 [data-collector]  validate + copy ──► artifacts/raw/kb + manifest (snapshot kb-…)  (+ gs://…/snapshots/<id>/ on GCP)
        │                                                            │
 [kb-preprocess]   chunk ──► artifacts/kb/chunks.jsonl, manifest.json│      (data-processor image)
 [kb-embed-load]   embed (all-MiniLM-L6-v2) ──► ChromaDB care_kb      │      (data-processor image)
        │                                                            │
 [retrieval-demo]  3 queries ──► artifacts/retrieval/retrieval_examples.md   (rag-service image)
 [retrieval-eval]  32 labelled questions ──► artifacts/retrieval/eval.md     (rag-service image)
        │                                                            │
     (rag :8002 hybrid + rerank, /answer)  ◄──────── api :8000 ◄── [case-ingest] audio ► storage ► transcript ► agent ► Postgres
                                                                   │            ► artifacts/case/visit_report.pdf
                                                                frontend :8080
```

| # | Container (compose service) | Image (folder) | Kind | Input | Output |
|---|---|---|---|---|---|
| 1 | `postgres` | postgres:16-alpine (official) | store :5432 | `db/init/*.sql` | relational data |
| 2 | `chromadb` | chromadb/chroma:0.6.3 (official) | store :8001 | vectors | collection `care_kb` |
| 3 | `data-collector` | betterpaws-data-collector (`src/data-collector`) | job | `knowledge_base/sources.csv`, `docs/*.md` | `artifacts/raw/kb/*.md`, `raw/manifest.json` (snapshot id, validation) |
| 4 | `kb-preprocess` | betterpaws-data-processor (`src/data-processor`) | job | `artifacts/raw/kb` | `artifacts/kb/chunks.jsonl`, `manifest.json` |
| 5 | `kb-embed-load` | betterpaws-data-processor | job | chunks | ChromaDB `care_kb` (reset each run), `vectordb.json` |
| 6 | `retrieval-demo` | betterpaws-rag (`src/rag-service`) | job | example queries | `artifacts/retrieval/retrieval_examples.{md,json}` |
| 7 | `retrieval-eval` | betterpaws-rag | job | `knowledge_base/eval/retrieval_gold.jsonl` | `artifacts/retrieval/eval.{md,json}` |
| 8 | `rag` | betterpaws-rag | service :8002 | ChromaDB | `POST /answer` cited answer, `GET /stats` |
| 9 | `api` | betterpaws-api (`src/api-service`) | service :8000 | Postgres, storage, rag | REST API (`/docs`) |
| 10 | `case-ingest` | betterpaws-api | job | FCKD case folder | Postgres rows, stored audio, `artifacts/case/*` |
| 11 | `frontend` | betterpaws-frontend (`src/frontend-app`) | service :8080 | api | mobile web UI |
| – | `deployment` | betterpaws-deployment (`src/deployment`) | tool (profile `deploy`) | your gcloud login | VMs, bucket, registry (bash scripts) |

Ordering uses `depends_on` with `service_completed_successfully` (jobs) and `service_healthy` (Postgres,
rag and api healthchecks). If a job fails, nothing downstream starts (`docker compose up` reports
"dependency failed to complete"). Our images use `pull_policy: build`, so `up` always rebuilds them from the
current code; unchanged layers come from the cache.

## 2. Images, dependencies and build

| Image | Dockerfile | Python deps | Entrypoints | Size |
|---|---|---|---|---|
| betterpaws-data-collector | `src/data-collector/Dockerfile` | `pyproject.toml` + `uv.lock` | `python collect.py` | small |
| betterpaws-data-processor | `src/data-processor/Dockerfile` | `pyproject.toml` + `uv.lock` | `python -m pipeline.chunk` · `pipeline.embed_load` | MiniLM baked in |
| betterpaws-rag | `src/rag-service/Dockerfile` | `pyproject.toml` + `uv.lock` | `uvicorn app:app` · `python -m pipeline.retrieve_demo` · `pipeline.eval_retrieval` | MiniLM + reranker baked in |
| betterpaws-api | `src/api-service/Dockerfile` | `pyproject.toml` + `uv.lock` | `uvicorn app.main:app` · `python -m app.scripts.seed` | |
| betterpaws-frontend | `src/frontend-app/Dockerfile` | none (nginx + static JS) | nginx | |
| betterpaws-deployment | `src/deployment/Dockerfile` | `pyproject.toml` (no runtime deps; pytest) + pinned `google-cloud-cli` | `bash` | |

* Dependencies install with `uv sync --frozen --no-dev` from the committed lockfile, so every build gets the
  same versions. After editing a `pyproject.toml`, run `uv lock` in that folder and commit the new `uv.lock`.
* Build context is the repo root (images bake in `knowledge_base/`, `data/`, `db/init`).
  Build a single image: `docker build -f src/data-processor/Dockerfile -t betterpaws-data-processor .`
* data-processor and rag-service both pin `chromadb==0.6.3`, so documents and queries use the same
  all-MiniLM-L6-v2 model; rag refuses to answer if the collection's `embed_model` differs from its own.
* Each image is labelled with the git commit (`GIT_SHA` build arg → `org.opencontainers.image.revision`).
* `docker images` lists the images (screenshot for the milestone).

## 3. Run instructions

```bash
git clone <repo> && cd betterpaws
cp .env.example .env        # optional; without it everything runs offline (local storage, gold transcripts)
docker compose up           # ONE command: build images + whole pipeline, then the app stays up (Ctrl-C stops it)
```

The pipeline is finished when the 6 jobs have exited with code 0 (`docker compose ps -a`). Each job writes its
own log to `artifacts/logs/<job>.log`; to save one file with everything:
`docker compose ps -a > artifacts/logs/run.log && docker compose logs --no-color --timestamps >> artifacts/logs/run.log`.

| Want to… | Command |
|---|---|
| run in the background | `docker compose up -d` |
| see status / images / follow logs | `docker compose ps -a` · `docker images` · `docker compose logs -f kb-embed-load` |
| retrieve for your own question | `docker compose run --rm retrieval-demo python -m pipeline.retrieve_demo "how often should a senior cat see the vet?"` |
| full cited RAG answer | `curl -s localhost:8002/answer -H 'content-type: application/json' -d '{"question": "how can I help my cat drink more?"}'` |
| rerun one job (e.g. after editing the KB) | `docker compose run --rm data-collector` (then `kb-preprocess`, `kb-embed-load`) |
| stop / start from zero | `docker compose down` · `docker compose down -v` (also deletes the database volumes) |
| unit tests (same as CI) | `cd src/<service> && uv run pytest` |

`.env` switches: `STORAGE_BACKEND=gcs` (shared bucket) or `local`; `SEED_USE_ASR=1` makes case-ingest
transcribe the 12 WAVs with Google Speech-to-Text instead of using gold transcripts; `LLM_API_KEY` turns on
LLM extraction and LLM answers (empty = rule-based extractor + extractive answers).

## 4. Data versioning

Every dataset has a **content-addressed snapshot ID**: sha256 over (relative path, file sha256) of all its
files. The same files give the same ID on every machine, and any edit gives a new one.

| Dataset | Path | Snapshot ID (current) | Used by |
|---|---|---|---|
| care_kb | `knowledge_base/docs` (23 files) | `kb-db1ee2a637b0` | data-collector → data-processor (kb-preprocess → kb-embed-load) → rag-service (rag, retrieval-demo, retrieval-eval) |
| rag_eval | `knowledge_base/eval` (1 file, 32 questions) | `eval-27ff27104b69` | rag-service: retrieval-eval |
| fckd_case01 | `data/observations/fckd_case01` (19 files) | `case-f112152f5b18` | api-service: case-ingest, `tools/evaluate_case.py`, `tools/asr_wer_eval.py` |

* `data/VERSIONS.json` (written by `python3 tools/data_version.py`) records the IDs, per-file hashes and consumers. CI fails
  if data changes without updating it (`python tools/data_version.py --check`).
* data-collector writes the KB snapshot ID to `artifacts/raw/manifest.json` (and on GCP freezes the files in
  `gs://…/snapshots/<id>/`); kb-preprocess recomputes it on its input and **stops if it differs**, so the
  processor can never chunk a different version than the collector validated.
* At run time every job recomputes the ID and stamps it into its output: `artifacts/kb/manifest.json`,
  the ChromaDB collection metadata (`kb_snapshot`, `embed_model`, `chunker`), and `artifacts/case/case_ingest.json`.
  So `GET /stats` on rag shows exactly which KB version the vector DB holds.
* On GCP (`STORAGE_BACKEND=gcs`) data-collector freezes the KB in `gs://ac215-project-betterpaws/snapshots/<snapshot-id>/`.
* Code version: the image label and the `run_*.log` header carry the git commit.
* Why not DVC yet: the data is 2.9 MB and lives in git. Once the team records real audio (hundreds of MB),
  move `data/observations` to DVC with remote `gs://ac215-project-betterpaws/dvc`; the snapshot IDs stay as
  the cross-check.

## 5. RAG pipeline

| Stage | Where | Details |
|---|---|---|
| Collection | `data-collector`: `knowledge_base/sources.csv` + `docs/*.md` → validated `artifacts/raw/kb` | 23 owner-facing pages (Cornell FHC ×17, iCatCare ×3, VCA ×2, IRIS), YAML front matter: doc_id, title, publisher, source_url, topic, species, updated, content_type |
| Chunking | `src/data-processor/kb.py`, step `kb-preprocess` | structure-aware: split on `##`/`###` headings, then pack whole sentences up to 900 chars; overlap = trailing whole sentences (≤150 chars, never cuts a word); "title - section" prefix; drop exact duplicate passages (sha1). Result: 157 chunks, median 363 chars |
| Vectorization | `src/data-processor`, step `kb-embed-load` | all-MiniLM-L6-v2 (384-d, ONNX) via chromadb `DefaultEmbeddingFunction`; cosine HNSW |
| Vector DB | `chromadb` container | collection `care_kb`; metadata filter on `species` / `topic` |
| Keyword search | `src/rag-service/retrieval.py` | BM25 (Okapi, `rank-bm25`) over the same chunks, index built from ChromaDB so both retrievers see one KB snapshot |
| Fusion | `retrieval.py` | Reciprocal Rank Fusion of dense top-20 + BM25 top-20, k=60 |
| Reranking | `retrieval.py` | cross-encoder `ms-marco-MiniLM-L6-v2`, ONNX (no PyTorch; baked into the image, pinned commit + sha256) rescores the 20 fused candidates |
| Answer | rag `/answer` | keep passages with cosine ≥ 0.35 (sufficiency gate, same meaning in every mode), max 4 to the LLM in reranked order; scope rules refuse dosing/diagnosis; emergency short-circuit. `RAG_MODE=vector\|bm25\|hybrid\|rerank` (default rerank) |

### End-to-end retrieval example

Input query: **"How can I get my cat with kidney disease to drink more water?"**

Retrieved context (top-3 after hybrid retrieval + rerank, from `docs/sample_run_local/retrieval/retrieval_examples.md`):

| Rank | Cosine | Dense rank | BM25 rank | Rerank | Chunk | Source · section |
|---|---|---|---|---|---|---|
| 1 | 0.757 | 1 | 2 | 5.92 | `icatcare_hydration::000` | International Cat Care, *How to encourage your cat to drink* · Which cats may benefit from drinking more |
| 2 | 0.696 | 6 | 11 | 3.15 | `cornell_kidney_stones::005` | Cornell FHC, *Bladder and Kidney Stones* · Prevention (more water intake) |
| 3 | 0.747 | 2 | 20 | 2.11 | `icatcare_ckd::004` | International Cat Care, *Chronic kidney disease (CKD) in cats* · Treatment (hydration, fountains) |

The rag service turns the passages above score 0.35 into a cited answer (`POST localhost:8002/answer`). Without an LLM key it
is extractive, e.g. "Extra water intake can help cats with kidney disease… [1] Treatment aims to manage
symptoms… [2] … [3]", with `citations` listing title, publisher, URL, section, score and chunk id.
Two more queries (CKD warning signs, giving subcutaneous fluids) are in the same file.

### Retrieval experiments (step `retrieval-eval`)

32 questions labelled with the documents that answer them (`knowledge_base/eval/retrieval_gold.jsonl`): 20 in
owner wording ("paraphrase") and 12 with exact clinical terms ("keyword": SDMA, IRIS, mirtazapine, lilies…).
A hit counts when the chunk comes from a relevant document. Full per-question ranks: `artifacts/retrieval/eval.md`.

| Mode | Hit@1 | Hit@4 | Recall@4 | MRR@20 | Hit@1 paraphrase | Hit@1 keyword | ms/query (laptop Docker) |
|---|---|---|---|---|---|---|---|
| vector (MiniLM) | 0.781 | 0.969 | 0.891 | 0.868 | 0.70 | 0.917 | 93–200 |
| BM25 | 0.594 | 0.812 | 0.750 | 0.718 | 0.60 | 0.583 | 130–150 |
| hybrid (BM25 + vector, RRF) | 0.719 | 0.906 | 0.865 | 0.808 | 0.55 | **1.00** | 150–340 |
| **hybrid + rerank (default)** | **0.812** | **0.969** | **0.891** | **0.885** | 0.70 | **1.00** | 470–1530 |

The quality numbers are identical across 4 runs. Latency is a range because Docker Desktop on the laptop is
noisy (the same 20 reranker pairs took 0.3–0.7 s between runs); measure again on the e2-standard-4 VM.

What we learned and what we do next:

* Dense MiniLM is already strong on this small, clean KB (157 chunks). BM25 alone is clearly worse on owner
  wording ("hasn't pooped" vs "constipation").
* Plain RRF helps keyword questions (every keyword question gets a relevant top hit) but hurts paraphrases,
  because equal-weight fusion lets weak BM25 matches outrank good dense matches.
* The cross-encoder recovers the paraphrase losses and keeps the keyword gains: best on every metric, but it is
  the slowest step (about 0.5–1.5 s per query on CPU). We keep it as the default and set `RAG_MODE=vector`
  if latency matters more.
* The test set is small: one question = 3 points of Hit@1, so the rerank vs vector difference is a trend, not proof.
* Known failure: "My cat has not pooped in three days" (q21) is rank 1 with vectors but rank 13 after reranking;
  the MS MARCO cross-encoder does not link casual wording to clinical terms. Hyperthyroidism (q25) is weak in
  every mode.
* Next iteration: grow the test set to ~100 questions written by the team, try weighted RRF (dense weight > BM25)
  and a larger reranker (e.g. bge-reranker-base, ONNX), and add owner-language synonyms to section text.

## 6. Sample input → output artifact (case pipeline)

Input: 12 voice notes `data/observations/fckd_case01/audio/m01–m12.wav` + `pet_profile.json`.
Output: `artifacts/case/visit_report.pdf` (evidence-linked visit report, Sep 21 – Oct 1), plus
`case_ingest.json` with the agent's decision for every note (new / correction / clarify / duplicate /
conflict / query) and where each raw audio file was stored. Log excerpt from `docs/sample_run_local/logs/case-ingest.log`:

```
[case-ingest] INFO case=fckd_case01 snapshot=case-f112152f5b18 files=19 storage=local stt=gold transcripts
[case-ingest] INFO m03 done                 ['correction']
[case-ingest] INFO m05 needs_clarification  ['clarify']
[case-ingest] INFO m08 done                 ['duplicate']
[case-ingest] INFO m10 done                 ['conflict']
[case-ingest] INFO events in DB=8  visit report -> …/reports/pets/p_mimi/rp_….pdf (+ artifacts/case/visit_report.pdf)
```

## 7. App skeleton (mock-up)

`http://localhost:8080`: five tabs that call the real back end, matching the Milestone 1 wireframe
(Figure 2): Home (pet profile + versioned timeline), Record (hold-to-record or type, then
confirm/clarify), Report (preview with `[m01]` citations that play the voice note, then export PDF),
Ask (cited RAG answers), Groups / Newsletter.

**Changes since Milestone 1:** single user and no photos (roles and image evidence moved to later
milestones). Speech-to-text runs on Google Speech-to-Text instead of a self-hosted model; Whisper is kept
as an offline WER baseline. Audio, PDFs and KB sources live in one Cloud Storage bucket. The
reconciliation decisions are now explicit and testable (new / duplicate / supplement / correction /
conflict / clarify), and every report sentence must cite a message id.

## 8. Evidence checklist for the submission

- [ ] Screenshot: Console > Compute Engine > VM instances with `bp-dev-*` running (or `gcloud compute instances list`)
- [ ] Screenshot: `docker images` on the VM: the 5 `betterpaws-*` images we build + postgres:16-alpine, chromadb/chroma:0.6.3
- [ ] Screenshot: `docker compose ps -a` on the VM: postgres, chromadb, rag, api, frontend `Up`, and the 6 jobs `Exited (0)`
- [ ] `artifacts/logs/` from `docker compose up` on a VM (add next to `docs/sample_run_local`)
- [ ] `artifacts/retrieval/retrieval_examples.md` (real MiniLM scores) and `artifacts/case/visit_report.pdf`
- [ ] Screenshot of the app: Record tab clarification, Report tab with citations, Ask tab with sources
