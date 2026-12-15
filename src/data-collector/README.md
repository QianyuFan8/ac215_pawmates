# data-collector

Pipeline step 0: gathers the raw care sources, validates them, and publishes one versioned raw snapshot that
data-processor consumes. Runs as the one-shot compose job `data-collector`.

| In | Out |
|---|---|
| `knowledge_base/sources.csv` (37 rows: doc_id, title, publisher, URL, topic, ...) + `knowledge_base/docs/*.md` | `artifacts/raw/kb/*.md` (input of data-processor) |
| | `artifacts/raw/manifest.json`: snapshot id, per-file sha256 / words / URL / errors |
| | `gs://$GCS_BUCKET/kb/docs/` and `gs://$GCS_BUCKET/snapshots/<snapshot id>/` (only with `STORAGE_BACKEND=gcs`) |

Validation (the job fails and nothing downstream runs if any file fails): every CSV row has a file, the front
matter has `doc_id, title, publisher, source_url, topic, species, content_type`, `doc_id` and `source_url`
match the CSV, the body has `##` sections (data-processor chunks by section), and at least 50 words.

## Modes

* `COLLECT_MODE=curated` (default): the paraphrased summaries in `knowledge_base/docs` (safe to keep in git).
* `COLLECT_MODE=full_text`: fetches each publisher page with trafilatura. Local use only: check each site's
  terms (VCA/LifeLearn is marked no-redistribution) and never commit the output.
  `docker compose run --rm -e COLLECT_MODE=full_text data-collector`

## Files

* `collect.py`: collection, validation, snapshot id, upload to Cloud Storage (`STORAGE_BACKEND=gcs`)
* `fetch_full_text.py`: full-text fetcher for `COLLECT_MODE=full_text`

## Build, run, test

```bash
docker build -f src/data-collector/Dockerfile -t betterpaws-data-collector .   # from the repo root
docker compose run --rm data-collector
cd src/data-collector && uv run pytest     # validation rules, all 23 real sources valid, snapshot id = data/VERSIONS.json
```

Environment: `COLLECT_MODE`, `STORAGE_BACKEND`, `GCS_BUCKET`, `GOOGLE_CLOUD_PROJECT`, `ARTIFACTS_DIR`.
