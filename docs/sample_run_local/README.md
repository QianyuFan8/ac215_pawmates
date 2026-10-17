# Sample run (local Docker, real embeddings)

Outputs of `docker compose up` on a laptop (Docker Desktop, macOS), default `.env` (offline:
local storage, gold transcripts, no LLM key, all-MiniLM-L6-v2 embeddings). Same images and data
snapshots as the VM run: `kb-db1ee2a637b0`, `case-f112152f5b18`.

* `logs/run_*.log`: container status, image list + full logs of the run; `logs/<step>.log`: per-job logs
* `raw/`: data-collector output (validated raw snapshot + manifest)
* `kb/`: chunks, manifest (snapshot id), vector DB summary
* `retrieval/retrieval_examples.md`: query → retrieved context (end-to-end retrieval evidence)
* `retrieval/eval.md`: vector vs BM25 vs hybrid vs rerank on 32 labelled questions
* `case/visit_report.pdf`: sample input (12 voice notes) → output artifact

Add `artifacts/logs/` from `docker compose up` on a team VM next to this for the cloud evidence.
