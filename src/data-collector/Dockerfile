# build context = repo root:  docker build -f src/data-collector/Dockerfile -t betterpaws-data-collector .
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
COPY src/data-collector/pyproject.toml src/data-collector/uv.lock ./
RUN uv sync --frozen --no-dev
COPY src/data-collector/*.py ./
# the source list + curated pages are baked in, so the job also runs on Cloud Run without a volume
COPY knowledge_base/sources.csv /srv/knowledge_base/sources.csv
COPY knowledge_base/docs /srv/knowledge_base/docs
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
ENV SOURCES_CSV=/srv/knowledge_base/sources.csv KB_SOURCE_DIR=/srv/knowledge_base/docs ARTIFACTS_DIR=/artifacts \
    COLLECT_MODE=curated GIT_SHA=$GIT_SHA
CMD ["python", "collect.py"]
