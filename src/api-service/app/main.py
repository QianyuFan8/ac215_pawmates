from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import llm, storage
from .routers import misc, observations

app = FastAPI(title="BetterPaws Lite API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(observations.router)
app.include_router(misc.router)


@app.on_event("startup")
def startup():
    storage.ensure_buckets()


@app.get("/health")
def health():
    return {"ok": True, "llm": "configured" if llm.available() else "rule-based fallback"}
