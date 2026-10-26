# Sample run on the GCP VM (milestone evidence)

One clean `docker compose down -v && docker compose up -d` on the team VM, 2026-10-21 (UTC 01:50),
with the Google Cloud services on (SETUP.md §6):

| | |
|---|---|
| VM | `instance-20261017-224131`, project ID `ac215-project-509923`, zone us-central1-a |
| Machine | e2-standard-4 (4 vCPU, 16 GB), Debian 13, 50 GB boot disk |
| Docker | Engine 29.9.1, Compose v5.6.0 |
| Identity | the VM's default service account (access scope `cloud-platform`); no API key or JSON key file |
| `.env` | `STORAGE_BACKEND=gcs`, `STT_BACKEND=google`, `SEED_USE_ASR=1`, `LLM_API_KEY=adc`, `LLM_MODEL=google/gemini-3.5-flash` |
| Cloud services used | Speech-to-Text v2 (12 voice notes), Cloud Storage `gs://ac215-project-509923-betterpaws`, Gemini on Vertex AI (event extraction, report summary, RAG answers) |
| Data versions | care_kb `kb-db1ee2a637b0` (23 files), fckd_case01 `case-f112152f5b18` (19 files), rag_eval `eval-27ff27104b69` |

| Path | What it shows |
|---|---|
| `logs/ps.txt` | `docker compose ps -a`: 7 jobs `Exited (0)`, 5 services `Up` |
| `logs/images.txt` | `docker images`: 5 images we build + postgres:16-alpine + chromadb/chroma:0.6.3 |
| `logs/gcs_bucket.txt` | the bucket after the run: `audio/` (12 voice notes), `kb/docs/`, `snapshots/kb-db1ee2a637b0/`, `reports/` |
| `logs/run.log` | all container logs of the run (health-check lines removed) |
| `logs/<job>.log` | one log per pipeline job; `case-ingest.log` starts with `storage=gcs stt=google` |
| `raw/` | data-collector: validated raw snapshot + `manifest.json` (snapshot id, per-file checks, GCS snapshot path) |
| `kb/` | data-processor: `chunks.jsonl` (157 chunks), `manifest.json`, `vectordb.json` |
| `retrieval/retrieval_examples.md` | **end-to-end retrieval**: 3 questions → top-3 retrieved passages with scores |
| `retrieval/ask_gemini.json` | **question → answer**: a hydration question answered by Gemini with `[1]` `[2]` citations (`generator: google/gemini-3.5-flash`) |
| `retrieval/eval.md` | vector vs BM25 vs hybrid vs rerank on 32 labelled questions (latency measured on this VM) |
| `retrieval/scope_eval.md` | scope guard on 24 labelled questions (dosing / diagnosis / treatment change / emergency) |
| `case/visit_report.pdf` | **sample input → output**: 12 voice notes → transcripts → agent → evidence-linked visit report (Gemini summary, cited) |
| `case/case_ingest.json` | the agent's decision for each of the 12 notes and where each audio file is stored in the bucket |

**Agent decisions with Gemini extraction differ from the gold labels** (9 events in the database vs 8 in the
gold timeline): m07 is split into two new events, m08 is a supplement instead of a duplicate, and m11 produces
new + supplement + conflict. The decision rules are the same; the LLM extracts the candidates differently from
the rule-based extractor (which matches the gold case 13/13 but was written against it). Measuring the LLM
extractor against more cases is a next step.
