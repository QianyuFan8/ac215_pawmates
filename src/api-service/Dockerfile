# build context = repo root:  docker build -f src/api-service/Dockerfile -t betterpaws-api .
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
# 1) dependencies from the lockfile (cached layer, reproducible)
COPY src/api-service/pyproject.toml src/api-service/uv.lock ./
RUN uv sync --frozen --no-dev
# 2) code + baked-in data (schema, demo case) so Cloud Run jobs need no volume
COPY src/api-service/app ./app
COPY db/init /srv/db
COPY data /srv/data
ARG GIT_SHA=dev
LABEL org.opencontainers.image.source="betterpaws" org.opencontainers.image.revision=$GIT_SHA
ENV PORT=8000 DATA_DIR=/srv/data SCHEMA_DIR=/srv/db GIT_SHA=$GIT_SHA
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=20 CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://localhost:{os.environ[\"PORT\"]}/health')"
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
