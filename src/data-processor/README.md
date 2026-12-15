# data-processor

Turns the collected care pages into searchable vectors. One image, two one-shot compose jobs:

| Compose job | Command | In | Out |
|---|---|---|---|
| `kb-preprocess` | `python -m pipeline.chunk` | `artifacts/raw/kb/*.md` (from data-collector) | `artifacts/kb/chunks.jsonl`, `artifacts/kb/manifest.json` |
| `kb-embed-load` | `python -m pipeline.embed_load` | chunks | ChromaDB collection `care_kb` (reset each run), `artifacts/kb/vectordb.json` |

* **Chunking** (`kb.py`): structure-aware. Split on `##`/`###` headings; pack whole sentences up to 900
  chars; overlap = trailing whole sentences (≤150 chars); prefix "title - section"; drop exact duplicate
  passages. Result: 243 chunks from 37 documents, median 424 chars (157 chunks from the original 23).
* **Embedding** (`vectordb.py`): all-MiniLM-L6-v2 (384-d, ONNX) via chromadb `DefaultEmbeddingFunction`,
  baked into the image; cosine HNSW. The collection metadata records `kb_snapshot`, `embed_model`, `chunker`.
* **Version check**: kb-preprocess recomputes the snapshot id of its input and stops if it differs from
  `artifacts/raw/manifest.json` written by data-collector.
* rag-service pins the same `chromadb==0.6.3`, so queries use the same model as the stored vectors.

## Build, run, test

```bash
docker build -f src/data-processor/Dockerfile -t betterpaws-data-processor .   # from the repo root
docker compose run --rm kb-preprocess && docker compose run --rm kb-embed-load
cd src/data-processor && uv run pytest     # chunking, sentence overlap, dedupe, snapshot ids
```

Environment: `KB_DIR` (compose: `/artifacts/raw/kb`; image default: the KB baked in, for a Cloud Run job),
`CHROMA_URL`, `RAG_COLLECTION`, `EMBED_BACKEND` (default | hash for offline tests), `ARTIFACTS_DIR`.
On Cloud Run the same image runs as the job `bp-kb-load` (see `src/deployment/deploy_cloudrun.sh kb`).
