# api-service

FastAPI back end for BetterPaws: Record & Reconcile agent, timeline, evidence-linked visit reports (PDF),
Ask (proxies to rag-service), support groups and newsletter. The same image also runs the `case-ingest` job.

| Compose service | Command | Kind | Output |
|---|---|---|---|
| `api` | `uvicorn app.main:app` (default CMD) | service :8000 | REST API, docs at `/docs` |
| `case-ingest` | `python -m app.scripts.seed` | job | Postgres rows, stored audio, `artifacts/case/{case_ingest.json, visit_report.pdf}` |

## Files

* `app/main.py`, `app/routers/`: endpoints (`/observations/audio|text`, `/pending`, `/timeline`, `/reports`, `/ask`, `/groups`, `/newsletter`, `/me`)
* `app/agent/`: `extract.py` (rule-based or LLM extraction), `timeparse.py` (relative times), `reconcile.py`
  (new / duplicate / supplement / correction / conflict / clarify), `pipeline.py`, `pg_store.py`
* `app/stt.py` (Google Speech-to-Text v2), `app/storage.py` (local volume or GCS), `app/report.py` (PDF), `app/db.py`
* `app/scripts/seed.py`: case-ingest pipeline step for one case, `SEED_CASE` (default `data/observations/case01`)
* `app/conditions/`: disease config packs (event types per condition), read by the extractor and the report

## Build and run

```bash
docker build -f src/api-service/Dockerfile -t betterpaws-api .     # from the repo root
docker compose up --build api case-ingest                          # starts postgres + rag first
```

Environment: `DATABASE_URL`, `RAG_URL`, `STORAGE_BACKEND` (local | gcs), `GCS_BUCKET`, `STT_BACKEND` (none | google),
`SEED_USE_ASR`, `LLM_API_KEY` (empty = rule-based extractor). See the repo `.env.example`.

## Dependencies and tests

`pyproject.toml` + `uv.lock`; the image installs with `uv sync --frozen --no-dev`. After changing dependencies run `uv lock`.

```bash
cd src/api-service && uv run pytest     # time parsing, extraction, gold-case regression; no database needed
```
