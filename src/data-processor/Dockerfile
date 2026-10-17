# build context = repo root:  docker build -f src/data-processor/Dockerfile -t betterpaws-data-processor .
# One image, two pipeline steps:  python -m pipeline.chunk  |  python -m pipeline.embed_load
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
COPY src/data-processor/pyproject.toml src/data-processor/uv.lock ./
RUN uv sync --frozen --no-dev
# bake the all-MiniLM-L6-v2 ONNX model into the image (same model rag-service uses for queries)
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as D; D()(['warm up'])"
COPY src/data-processor/*.py ./
COPY src/data-processor/pipeline ./pipeline
# fallback input when no data-collector output is mounted (e.g. a Cloud Run job); compose sets KB_DIR=/artifacts/raw/kb
COPY knowledge_base/docs /srv/kb/docs
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
ENV KB_DIR=/srv/kb/docs ARTIFACTS_DIR=/artifacts GIT_SHA=$GIT_SHA
CMD ["python", "-m", "pipeline.chunk"]
