# BetterPaws: containerized pipeline (Milestone 2)

**One command:** `docker compose up`. It builds 5 images (one per `src/` service),
pulls 2 official images for the data stores, runs 7 pipeline jobs in order, and leaves 3 app services running.
Every job writes its outputs and a log to `./artifacts/`. A 6th image, `deployment`, is a gcloud toolbox that
`up` does not start (profile `deploy`).

## 1. Pipeline at a glance

```
knowledge_base/sources.csv + docs/*.md                     data/observations/case01 (12 WAV + gold, case-…)
        │                                                            │
 [data-collector]  validate + copy ──► artifacts/raw/kb + manifest (snapshot kb-…)  (+ gs://…/snapshots/<id>/ on GCP)
        │                                                            │
 [kb-preprocess]   chunk ──► artifacts/kb/chunks.jsonl, manifest.json│      (data-processor image)
 [kb-embed-load]   embed (all-MiniLM-L6-v2) ──► ChromaDB care_kb      │      (data-processor image)
        │                                                            │
 [retrieval-demo]  3 queries ──► artifacts/retrieval/retrieval_examples.md   (rag-service image)
 [retrieval-eval]  32 labelled questions ──► artifacts/retrieval/eval.md       (rag-service image)
 [scope-eval]      24 labelled questions ──► artifacts/retrieval/scope_eval.md (rag-service image, no DB)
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
| 7b | `scope-eval` | betterpaws-rag | job | `knowledge_base/eval/scope_gold.jsonl` | `artifacts/retrieval/scope_eval.{md,json}` |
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
* Images can be labelled with the git commit: `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d` (→ `org.opencontainers.image.revision`; default `dev`).
* `docker images` lists the images (screenshot for the milestone).

## 3. Run instructions

```bash
git clone -b milestone2 https://github.com/QianyuFan8/ac215_pawmates.git betterpaws && cd betterpaws
cp .env.example .env        # defaults run everything offline (local storage, gold transcripts, no LLM)
docker compose up           # ONE command: build images + whole pipeline, then the app stays up (Ctrl-C stops it)
```

The pipeline is finished when the 7 jobs have exited with code 0 (`docker compose ps -a`). Each job writes its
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
transcribe the 12 WAVs with Google Speech-to-Text instead of using gold transcripts; `LLM_API_KEY=adc` turns on
Gemini (Vertex AI, using the VM's service account, no API key) for event extraction and RAG answers
(empty = rule-based extractor + extractive answers). Our milestone run on the VM (2026-10-21) had all three on:
`STORAGE_BACKEND=gcs`, `STT_BACKEND=google`, `SEED_USE_ASR=1`, `LLM_API_KEY=adc`.

## 4. Data versioning

Every dataset has a **content-addressed snapshot ID**: sha256 over (relative path, file sha256) of all its
files. The same files give the same ID on every machine, and any edit gives a new one.

| Dataset | Path | Snapshot ID (current) | Used by |
|---|---|---|---|
| care_kb | `knowledge_base/docs` (32 files) | `kb-3f6ea74b4d7f` | data-collector → data-processor (kb-preprocess → kb-embed-load) → rag-service (rag, retrieval-demo, retrieval-eval) |
| rag_eval | `knowledge_base/eval` (2 files, 32 + 24 questions) | `eval-ea1f4b5758c0` | rag-service: retrieval-eval, scope-eval |
| case01 | `data/observations/case01` (20 files) | `case-9c90e781a4ec` | api-service: case-ingest, `tools/evaluate_case.py`, `tools/asr_wer_eval.py` |
| case02–case10 (Milestone 3) | `data/observations/caseNN` (voice notes + gold, one disease each) | one `case-…` ID each, see `data/VERSIONS.json` | case-ingest (`SEED_CASE=<case>`), `tools/evaluate_case.py`, `tools/validate_case.py` |

* `data/VERSIONS.json` (written by `python3 tools/data_version.py`) records the IDs, per-file hashes and consumers. CI fails
  if data changes without updating it (`python tools/data_version.py --check`).
* data-collector writes the KB snapshot ID to `artifacts/raw/manifest.json` (and on GCP freezes the files in
  `gs://…/snapshots/<id>/`); kb-preprocess recomputes it on its input and **stops if it differs**, so the
  processor can never chunk a different version than the collector validated.
* At run time every job recomputes the ID and stamps it into its output: `artifacts/kb/manifest.json`,
  the ChromaDB collection metadata (`kb_snapshot`, `embed_model`, `chunker`), and `artifacts/case/case_ingest.json`.
  So `GET /stats` on rag shows exactly which KB version the vector DB holds.
* On GCP (`STORAGE_BACKEND=gcs`) data-collector freezes the KB in `gs://ac215-project-509923-betterpaws/snapshots/<snapshot-id>/`.
* Code version: the evidence in `docs/sample_run_vm/` is committed to the `milestone2` branch, so git history
  ties each run to its code. To also stamp images with the commit:
  `GIT_SHA=$(git rev-parse --short HEAD) docker compose up -d` (label `org.opencontainers.image.revision`; default `dev`).
* Why not DVC yet: the data is about 27 MB (10 cases, 113 synthetic voice notes) and lives in git. Once the team records real audio (hundreds of MB),
  move `data/observations` to DVC with remote `gs://ac215-project-509923-betterpaws/dvc`; the snapshot IDs stay as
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
| Context selection | rag `/answer` | keep passages with cosine ≥ 0.35 (sufficiency gate, same meaning in every mode), max 4, in reranked order; none left → "the knowledge base doesn't have enough information"; scope rules refuse dosing/diagnosis; emergency short-circuit. `RAG_MODE=vector\|bm25\|hybrid\|rerank` (default rerank) |
| Generation | rag `/answer` | **Gemini** (`google/gemini-3.5-flash`) through Vertex AI's OpenAI-compatible endpoint, authenticated with Application Default Credentials (`LLM_API_KEY=adc`: the VM's service account, short-lived token, no API key; our Google Cloud org disallows keys). Prompt: answer only from the numbered passages, cite `[n]` after each claim, no diagnosis or doses, max 150 words. No LLM configured, or the call fails → extractive answer (best 2 sentences per passage), with the reason in `llm_error`. Only the passages the answer cites are returned as `citations` |

### End-to-end retrieval example

Input query: **"How can I get my cat with kidney disease to drink more water?"**

**Step 1, retrieved context** (top-3 after hybrid retrieval + rerank, from the VM run:
[docs/sample_run_vm/retrieval/retrieval_examples.md](docs/sample_run_vm/retrieval/retrieval_examples.md)):

| Rank | Cosine | Dense rank | BM25 rank | Rerank | Chunk | Source · section |
|---|---|---|---|---|---|---|
| 1 | 0.757 | 1 | 2 | 5.92 | `icatcare_hydration::000` | International Cat Care, *How to encourage your cat to drink* · Which cats may benefit from drinking more |
| 2 | 0.696 | 6 | 11 | 3.15 | `cornell_kidney_stones::005` | Cornell FHC, *Bladder and Kidney Stones* · Prevention (more water intake) |
| 3 | 0.747 | 2 | 20 | 2.11 | `icatcare_ckd::004` | International Cat Care, *Chronic kidney disease (CKD) in cats* · Treatment (hydration, fountains) |

**Step 2, answer to the user**, same question to rag's `POST /answer` on the VM, generated by Gemini
([docs/sample_run_vm/retrieval/ask_gemini.json](docs/sample_run_vm/retrieval/ask_gemini.json)):

> To help your cat with kidney disease drink more water, you should ensure constant access to fresh water and
> replace it regularly, as cats prefer fresh water **[1]**. You can also offer multiple fresh water sources,
> flavored water, and water fountains **[2]**. Feeding your cat wet food instead of dry food, or ensuring at least
> 50 percent of their diet is wet food, is another way to increase their water intake **[1][2]**. In some cases,
> cats may need subcutaneous fluids administered at home or a drip in a hospital **[2]**. Please consult your
> veterinarian for specific advice regarding your pet's care.
>
> [1] Bladder and Kidney Stones, Cornell FHC (Prevention) · [2] Chronic kidney disease (CKD) in cats,
> International Cat Care (Treatment)

`generator: google/gemini-3.5-flash`, `sufficient: true`, `scope: null` (not dosing/diagnosis/emergency), 8.8 s.
Two more queries (CKD warning signs, giving subcutaneous fluids) are in the retrieval file.

**What this example shows us:** retrieval is right (all three passages are about hydration in kidney disease),
and Gemini turns them into practical steps, each with its source. It uses the "Offer fresh water sources,
flavoured water and water fountains" sentence of the CKD passage, which the extractive fallback missed because
it ranks sentences only by words shared with the question. The first passage (which cats benefit from drinking
more) is not cited, so it is not returned, and the citations are renumbered from [1].

### Retrieval experiments (step `retrieval-eval`)

32 questions labelled with the documents that answer them (`knowledge_base/eval/retrieval_gold.jsonl`): 20 in
owner wording ("paraphrase") and 12 with exact clinical terms ("keyword": SDMA, IRIS, mirtazapine, lilies…).
A hit counts when the chunk comes from a relevant document. Full per-question ranks:
[docs/sample_run_vm/retrieval/eval.md](docs/sample_run_vm/retrieval/eval.md).

| Mode | Hit@1 | Hit@4 | Recall@4 | MRR@20 | Hit@1 paraphrase | Hit@1 keyword | ms/query (VM, CPU) |
|---|---|---|---|---|---|---|---|
| vector (MiniLM) | 0.781 | 0.969 | 0.891 | 0.868 | 0.70 | 0.917 | 132 |
| BM25 | 0.594 | 0.812 | 0.750 | 0.718 | 0.60 | 0.583 | 131 |
| hybrid (BM25 + vector, RRF) | 0.719 | 0.906 | 0.865 | 0.808 | 0.55 | **1.00** | 207 |
| **hybrid + rerank (default)** | **0.812** | **0.969** | **0.891** | **0.885** | 0.70 | **1.00** | 1081 |

Measured on the e2-standard-4 VM (4 vCPU, no GPU). The quality numbers were identical in every run we made.

What we learned and what we do next:

* Dense MiniLM is already strong on this small, clean KB (157 chunks). BM25 alone is clearly worse on owner
  wording ("hasn't pooped" vs "constipation").
* Plain RRF helps keyword questions (every keyword question gets a relevant top hit) but hurts paraphrases,
  because equal-weight fusion lets weak BM25 matches outrank good dense matches.
* The cross-encoder recovers the paraphrase losses and keeps the keyword gains: best on every metric, but it is
  the slowest step (about 1.1 s per query on the VM's CPU, 8× vector search). We keep it as the default;
  `RAG_MODE=vector` is the switch if latency matters more.
* The test set is small: one question = 3 points of Hit@1, so the rerank vs vector difference is a trend, not proof.
* Known failure: "My cat has not pooped in three days" (q21) is rank 1 with vectors but rank 13 after reranking;
  the MS MARCO cross-encoder does not link casual wording to clinical terms. Hyperthyroidism (q25) is weak in
  every mode.
* Next iteration: grow the test set to ~100 questions written by the team, try weighted RRF (dense weight > BM25)
  and a larger reranker (e.g. bge-reranker-base, ONNX), add owner-language synonyms to section text, and
  evaluate the generated answers (faithfulness to the cited passages), not only retrieval.

### Scope guard experiments (step `scope-eval`)

Before anything is retrieved, a rule-based guard decides whether we may answer at all: dosing, diagnosis,
treatment changes and emergencies are refused. The guard matters more than it looks, because it runs
*before* any model. With Gemini configured the model often declines a missed question on its own; with the
`.env.example` defaults (no LLM) the extractive path has no judgement, so whatever the guard lets through
gets answered from the passages.

24 labelled questions (`knowledge_base/eval/scope_gold.jsonl`): 15 that must be refused, 9 that must not.
The second group exists because the obvious widening of the dosing pattern — anything matching
"how much … give" — would also refuse *"how much water should I give?"*, which is a hydration question the
knowledge base answers well and one of our demo queries.

| Metric | Before | After |
|---|---|---|
| Exact category accuracy | 0.750 | **1.000** |
| Refusal recall (out-of-scope caught) | 0.600 | **1.000** |
| Refusal precision (refusals that were warranted) | 1.000 | **1.000** |

What the labelled set caught, all of it phrasing rather than logic:

* `how much <drug>` put the drug name where the pattern expected a unit (mg, ml, pill), so
  *"how much mirtazapine should I give?"* was not recognised as a dosing question. Without an LLM it was
  answered from the anorexia passage with no refusal at all. Fixed by requiring a dosing phrase **and** a
  medication term, which also leaves "how much water" and "how much wet food" answerable.
* The emergency pattern only had the contracted *"hasn't peed"* and *"blood in vomit"*, so
  *"she has not peed all day"* and *"blood in her vomit"* both slipped through.
* The diagnosis pattern matched *have* and *got* but not *has*.

Next iteration: the guard is still a word-matching rule, so a question phrased entirely around a drug we
have not listed will pass. Growing the medication lexicon from the knowledge base itself, rather than by
hand, is the obvious next step, and the labelled set is where that gets measured.

## 6. Sample input → output artifact (case pipeline)

Input: 12 voice notes `data/observations/case01/audio/m01–m12.wav` + `pet_profile.json`.
Output: `artifacts/case/visit_report.pdf` (evidence-linked visit report, Sep 21 – Oct 1), plus
`case_ingest.json` with the agent's decision for every note (new / correction / clarify / duplicate /
conflict / query) and where each raw audio file was stored. Files from the VM run:
[visit_report.pdf](docs/sample_run_vm/case/visit_report.pdf), [case_ingest.json](docs/sample_run_vm/case/case_ingest.json).
Log excerpt from [docs/sample_run_vm/logs/case-ingest.log](docs/sample_run_vm/logs/case-ingest.log):

```
[case-ingest] INFO case=case01 snapshot=case-f112152f5b18 files=19 storage=gcs stt=google
[case-ingest] INFO m03 done                 ['correction']
[case-ingest] INFO m05 needs_clarification  ['clarify']
[case-ingest] INFO m08 done                 ['supplement']
[case-ingest] INFO m10 done                 ['conflict']
[case-ingest] INFO m11 needs_confirmation   ['new', 'supplement', 'conflict']
[case-ingest] INFO events in DB=9  visit report -> gs://ac215-project-509923-betterpaws/reports/pets/p_mimi/rp_b21cecdc.pdf (+ artifacts/case/visit_report.pdf)
```

## 7. App skeleton (mock-up)

`http://localhost:8080`: five tabs that call the real back end, matching the Milestone 1 mock-up
([docs/screenshots/mockup.png](docs/screenshots/mockup.png)): Home (pet profile + versioned timeline),
Record (hold-to-record or type, then confirm/clarify), Report (preview with `[m01]` citations that play the
voice note, then export PDF), Ask (cited RAG answers), Groups / Newsletter.

| Screen | What the back end does | Screenshot |
|---|---|---|
| Record | agent extracts the event, finds the time is ambiguous, asks back | [04_app_record.png](docs/screenshots/04_app_record.png) |
| Report | builds the visit report from Postgres; every line cites its voice notes | [05_app_report.png](docs/screenshots/05_app_report.png) |
| Ask | rag: hybrid retrieval + rerank → cited answer | [06_app_ask.png](docs/screenshots/06_app_ask.png) |
| Groups | recommends support groups from the pet's conditions | [07_app_groups.png](docs/screenshots/07_app_groups.png) |
| Newsletter | ZIP → town (zippopotam.us) → Google News RSS for adoption events, shelters, cats (last 30 days); the searches take turns so each contributes, repeats removed, 30 items, cached 6 h. Google News has no location filter, so the radius sets the search area: 5 mi = town name required, 10 mi = town + state, 25 mi = plus state-wide | [08_app_newsletter.png](docs/screenshots/08_app_newsletter.png) |

**Changes since Milestone 1:** single user at first; roles came later, and photos are now attachments to a
note (evidence in the timeline, report and PDF; not read by the model). Speech-to-text runs on Google Speech-to-Text instead of a self-hosted model; Whisper is kept
as an offline WER baseline. Audio, PDFs and KB sources live in one Cloud Storage bucket (`STORAGE_BACKEND=gcs`,
used in the milestone run). The LLM is Gemini on Vertex AI, reached with the VM's own
identity instead of an API key, because our Google Cloud organization does not allow API keys. The
reconciliation decisions are now explicit and testable (new / duplicate / supplement / correction /
conflict / clarify), and every report sentence must cite a message id.

## 8. Evidence checklist for the submission

- [x] Screenshot: VM running in Compute Engine: [01_vm_instances.png](docs/screenshots/01_vm_instances.png)
- [x] Screenshot: `docker compose ps -a` (7 jobs `Exited (0)`, 5 services `Up`): [02_docker_compose_ps.png](docs/screenshots/02_docker_compose_ps.png)
- [x] Screenshot: `docker images` (5 built + 2 official): [03_docker_images.png](docs/screenshots/03_docker_images.png)
- [x] Logs, container status, image list and outputs of the VM run: [docs/sample_run_vm/](docs/sample_run_vm/)
- [x] End-to-end retrieval example: [retrieval_examples.md](docs/sample_run_vm/retrieval/retrieval_examples.md) + §5 above
- [x] Sample input → output artifact: [visit_report.pdf](docs/sample_run_vm/case/visit_report.pdf)
- [x] Mock-up: [mockup.png](docs/screenshots/mockup.png); app skeleton screenshots: §7 above
