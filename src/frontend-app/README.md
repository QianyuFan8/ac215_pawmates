# frontend-app

Mobile web UI (app skeleton for the milestone mock-up): static HTML/JS served by nginx, which proxies
`/api/*` to api-service. Tabs: Home (pet profile + timeline), Record (hold-to-record or type, then
confirm/clarify), Report (preview with `[m01]` citations, export PDF), Ask (cited RAG answers), Groups / Newsletter.

## Files

* `public/index.html`, `public/app.js`, `public/style.css`: the UI (no build step)
* `default.conf.template`: nginx config; `${API_URL}` and `${PORT}` are filled in at container start

## Build and run

```bash
docker build -f src/frontend-app/Dockerfile -t betterpaws-frontend .   # from the repo root
docker compose up --build frontend                                     # http://localhost:8080
```

Environment: `API_URL` (default `http://api:8000`), `PORT` (8080).

## Dependencies and tests

There is no `pyproject.toml`: this container has no Python code (nginx:1.27-alpine + static files),
so there is nothing for uv to install. Static checks:

```bash
bash src/frontend-app/tests/check_static.sh
```
