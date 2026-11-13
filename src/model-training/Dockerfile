# build context = repo root:  docker build -f src/model-training/Dockerfile -t betterpaws-model-training .
# Training is a one-shot job, not a service. It reads data/scope, writes the model and the metrics to
# /artifacts, and logs the run to Weights & Biases (WANDB_API_KEY, or WANDB_MODE=offline).
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
COPY src/model-training/pyproject.toml src/model-training/uv.lock ./
RUN uv sync --frozen --no-dev
# the same all-MiniLM-L6-v2 the rag image bakes in, so training and serving embed identically
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as D; D()(['warm up'])"
COPY src/model-training/*.py ./
COPY src/rag-service/app.py src/rag-service/retrieval.py src/rag-service/vectordb.py src/rag-service/obs.py /srv/rag/
COPY data/scope /srv/data/scope
COPY knowledge_base/eval /srv/kb/eval
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
ENV ARTIFACTS_DIR=/artifacts GIT_SHA=$GIT_SHA
CMD ["python", "train.py"]
