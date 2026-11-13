import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from . import llm, obs, signin, storage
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
    return {"ok": True, "llm": "configured" if llm.available() else "rule-based fallback"}
