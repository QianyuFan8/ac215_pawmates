import logging
import time

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from . import llm, obs, schema, signin, storage
from .db import pool
from .routers import misc, observations, pets
from .routers import signin as signin_routes

obs.setup()
app = FastAPI(title="BetterPaws API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def log_errors(request: Request, call_next):
    """Every 5xx and every crash becomes one ERROR event (the route template, not the raw path, so ids
    don't split the counts). Successful requests are already in Cloud Run's request log."""
    t0 = time.time()
    try:
        resp = await call_next(request)
    except Exception:
        obs.log.exception("unhandled error", extra={"fields": {"event": "server_error", "method": request.method,
                          "route": _route(request), "status": 500, "latency_ms": int((time.time() - t0) * 1000)}})
        raise
    if resp.status_code >= 500:
        obs.event("server_error", logging.ERROR, method=request.method, route=_route(request), status=resp.status_code,
                  latency_ms=int((time.time() - t0) * 1000))
    return resp


def _route(request: Request) -> str:
    r = request.scope.get("route")
    return getattr(r, "path", request.url.path)
app.include_router(signin_routes.router)
app.include_router(pets.router)
app.include_router(observations.router)
app.include_router(misc.router)


@app.on_event("startup")
def startup():
    signin.check_config()
    storage.ensure_buckets()


@app.get("/health")
def health():
    """Liveness: the process is up. Deliberately touches nothing external, so it stays fast and cannot be
    turned red by a dependency. Readiness is a separate endpoint."""
    return {"ok": True, "llm": "configured" if llm.available() else "rule-based fallback"}


@app.get("/health/ready")
def ready(response: Response):
    """Readiness: can this revision actually serve requests? Checks the database answers and that every
    migration this code needs has been applied.

    Returns 503 when it cannot, so a Cloud Run startup probe keeps a half-configured revision out of
    service and an uptime check notices. `/health` returning 200 while every database route failed with
    `column "is_persona" does not exist` is exactly what this exists to prevent."""
    try:
        with pool().connection() as conn:
            conn.execute("SELECT 1")
            st = schema.status(conn)
    except Exception as e:
        obs.event("ready", logging.ERROR, outcome="db_unreachable", error=type(e).__name__)
        response.status_code = 503
        return {"ok": False, "db": "unreachable", "error": type(e).__name__}
    if not st["ok"]:
        obs.event("ready", logging.ERROR, outcome="schema_behind", missing=",".join(st["missing"]) or "-",
                  fresh=st["fresh"])
        response.status_code = 503
        return {"ok": False, "db": "ok", "schema": "behind", "missing": st["missing"], "fresh": st["fresh"],
                "hint": "run: python -m app.scripts.migrate  (deploy_cloudrun.sh migrate)"}
    return {"ok": True, "db": "ok", "schema": "current", "applied": st["applied"]}
