# Sample run on the GCP VM (milestone evidence)

One `docker compose up -d` on the team VM, 2026-10-17 (UTC 23:19):

| | |
|---|---|
| VM | `instance-20261017-224131`, project `ac215-project`, zone us-central1-a |
| Machine | e2-standard-4 (4 vCPU, 16 GB), Debian 13, 50 GB boot disk |
| Docker | Engine 29.9.1, Compose v5.6.0 |
| `.env` | defaults: `STORAGE_BACKEND=local`, gold transcripts, no LLM (rule-based extractor, extractive answers) |
| Data versions | care_kb `kb-db1ee2a637b0` (23 files), fckd_case01 `case-f112152f5b18` (19 files), rag_eval `eval-27ff27104b69` |

| Path | What it shows |
|---|---|
| `logs/ps.txt` | `docker compose ps -a`: 6 jobs `Exited (0)`, 5 services `Up` |
| `logs/images.txt` | `docker images`: 5 images we build + postgres:16-alpine + chromadb/chroma:0.6.3 |
| `logs/run.log` | all container logs of the run (health-check lines removed) |
| `logs/<job>.log` | one log per pipeline job |
| `raw/` | data-collector: validated raw snapshot + `manifest.json` (snapshot id, per-file checks) |
| `kb/` | data-processor: `chunks.jsonl` (157 chunks), `manifest.json`, `vectordb.json` |
| `retrieval/retrieval_examples.md` | **end-to-end retrieval**: 3 questions → top-3 retrieved passages with scores |
| `retrieval/eval.md` | vector vs BM25 vs hybrid vs rerank on 32 labelled questions (latency measured on this VM) |
| `case/visit_report.pdf` | **sample input → output**: 12 voice notes → evidence-linked visit report |
| `case/case_ingest.json` | the agent's decision for each of the 12 notes |
