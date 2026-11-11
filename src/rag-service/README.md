# rag-service

Answers care questions from the knowledge base. Reads the ChromaDB collection that data-processor fills;
it never writes it. One image (`betterpaws-rag`), three entrypoints:

| Compose service | Command | Kind | Output |
|---|---|---|---|
| `rag` | `uvicorn app:app` (default CMD) | service :8002 | `GET /health`, `GET /stats`, `POST /answer` |
| `retrieval-demo` | `python -m pipeline.retrieve_demo ["question"]` | job | `artifacts/retrieval/retrieval_examples.{md,json}` |
| `retrieval-eval` | `python -m pipeline.eval_retrieval` | job | `artifacts/retrieval/eval.{md,json}`: Hit@1, Hit@4, Recall@4, MRR per mode |

## Files

* `retrieval.py`: dense top-20 + BM25 top-20 → Reciprocal Rank Fusion (k=60) → ONNX cross-encoder
  `ms-marco-MiniLM-L6-v2` rerank (baked in, pinned commit + sha256; no PyTorch)
* `vectordb.py`: ChromaDB client + the same all-MiniLM-L6-v2 embedding as data-processor (for queries)
* `app.py`: scope check (no dosing/diagnosis), hybrid retrieval, cosine ≥ 0.35 sufficiency gate, cited answer
  (LLM or extractive); returns 503 if the collection is empty or was embedded with another model
* `pipeline/`: the demo and evaluation jobs

## Build and run

```bash
# from the repo root (build context = repo root)
docker build -f src/rag-service/Dockerfile -t betterpaws-rag .
docker compose up --build rag retrieval-demo retrieval-eval      # starts data-collector + data-processor first
```

Environment: `CHROMA_URL`, `RAG_COLLECTION` (care_kb), `EMBED_BACKEND` (must match data-processor),
`RAG_MODE` (vector | bm25 | hybrid | rerank, default rerank), `RAG_CANDIDATES` (20), `RAG_RRF_K` (60),
`RAG_RERANK` (1/0), `RERANK_MODEL_DIR`, `RAG_MIN_SCORE`, `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` (empty key = extractive answers), `LLM_REASONING_EFFORT` (`minimal` for Gemini: no thinking phase, about twice as fast; empty = model default).

## Dependencies and tests

`pyproject.toml` + `uv.lock`; the image installs with `uv sync --frozen --no-dev`. After changing dependencies run `uv lock`.

```bash
cd src/rag-service && uv run pytest     # BM25 tokens, metadata filter, RRF, eval metrics
```
