# Build context = repo root:
#   docker build --platform linux/amd64 -f src/model-training/Dockerfile -t betterpaws-model-training .
#
# One image, three jobs. `train.py` runs the whole thing in one process; `stages.py prepare|train|evaluate`
# runs the same code as three steps, which is what the Vertex AI pipeline invokes (src/workflow/pipeline.py).
#
# The repo layout is MIRRORED under /srv rather than flattened. train.py locates the dataset as
# parents[2] of its own path, so a flat copy puts it at /srv/train.py, makes parents[2] the filesystem root,
# and breaks every path - the reason the previous layout was never exercised. Mirroring also means a path
# printed inside the container is a path a reader can find in the checkout.
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
COPY src/model-training/pyproject.toml src/model-training/uv.lock ./
RUN uv sync --frozen --no-dev
# the same all-MiniLM-L6-v2 the rag image bakes in, so training and serving embed identically. Baked in at
# build time: a pipeline step must not depend on a model download at run time.
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as D; D()(['warm up'])"

COPY src/model-training/*.py /srv/src/model-training/
# the rule baseline is the production guard itself, not a copy of it: a copy would drift from the thing
# every reported comparison is against.
# app.py imports scope_classifier (Milestone 4); without it `prepare` crashed on `import app`. The training image
# is now built and run by CI on every change to the dataset or this folder, so a missing file shows up at once.
COPY src/rag-service/app.py src/rag-service/retrieval.py src/rag-service/vectordb.py src/rag-service/obs.py \
     src/rag-service/scope_classifier.py /srv/src/rag-service/
# the dataset's own checks, run by `stages.py prepare` before anything is embedded. These are the same two
# tools CI runs on every push, so "valid dataset" has one definition.
COPY tools/scope_build.py tools/scope_validate.py /srv/tools/
COPY data/scope /srv/data/scope
COPY knowledge_base/eval /srv/knowledge_base/eval

ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
ENV BETTERPAWS_ROOT=/srv ARTIFACTS_DIR=/artifacts GIT_SHA=$GIT_SHA WANDB_MODE=offline
CMD ["python", "src/model-training/train.py"]
