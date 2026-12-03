# build context = repo root:  docker build -f src/rag-service/Dockerfile -t betterpaws-rag .
# One image, four entrypoints: API (default CMD), python -m pipeline.{retrieve_demo,eval_retrieval,eval_scope}
# (chunking + embedding live in src/data-processor; both images pin chromadb==0.6.3 = same MiniLM model)
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
COPY src/rag-service/pyproject.toml src/rag-service/uv.lock ./
RUN uv sync --frozen --no-dev
# bake the all-MiniLM-L6-v2 ONNX model into the image (no download at run time / Cloud Run cold start)
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as D; D()(['warm up'])"
# bake the reranker too: cross-encoder/ms-marco-MiniLM-L6-v2, ONNX export, pinned commit + sha256 (no PyTorch needed)
ARG RERANK_REV=233902d25c440f23af6f7d6e94d2946bac0bee0a
RUN python - <<EOF
import hashlib, os, urllib.request
base = "https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/resolve/${RERANK_REV}/"
want = {"onnx/model.onnx": "5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a",
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"}
os.makedirs("/srv/models/rerank", exist_ok=True)
for src, sha in want.items():
    data = urllib.request.urlopen(base + src).read()
    assert hashlib.sha256(data).hexdigest() == sha, f"checksum mismatch for {src}"
    open("/srv/models/rerank/" + os.path.basename(src), "wb").write(data)
EOF
COPY src/rag-service/*.py ./
COPY src/rag-service/pipeline ./pipeline
# The frozen scope classifier: the artifact, and the SAME inference module model-training uses, so the two
# cannot drift. The build context is the repo root (docker-compose.yml and deploy_cloudrun.sh both build
# from there), and .dockerignore does not exclude src/model-training, so both are already in the context.
COPY src/model-training/scope_model.py ./scope_model.py
COPY src/model-training/trained/scope_model.json /srv/scope/scope_model.json
COPY knowledge_base/eval /srv/kb/eval
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
ENV PORT=8002 KB_EVAL=/srv/kb/eval/retrieval_gold.jsonl SCOPE_EVAL=/srv/kb/eval/scope_gold.jsonl RERANK_MODEL_DIR=/srv/models/rerank SCOPE_MODEL_PATH=/srv/scope/scope_model.json \
    ARTIFACTS_DIR=/artifacts GIT_SHA=$GIT_SHA
EXPOSE 8002
HEALTHCHECK --interval=10s --timeout=3s --retries=20 CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://localhost:{os.environ[\"PORT\"]}/health')"
CMD exec uvicorn app:app --host 0.0.0.0 --port ${PORT}
