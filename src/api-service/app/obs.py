"""Structured logs for Cloud Logging (production monitoring).

With LOG_FORMAT=json (set on Cloud Run by deploy_cloudrun.sh) every log line is one JSON object on stdout.
Cloud Logging reads `severity` and `message` and keeps the other keys as jsonPayload fields, which the
log-based metrics in src/deployment/setup_monitoring.py count and measure (jsonPayload.event = "ask", ...).
Without it (local docker compose) the same lines are plain text.

    event("ask", latency_ms=2800, outcome="ok")      -> {"severity":"INFO","message":"ask latency_ms=2800 outcome=ok",
                                                          "event":"ask","latency_ms":2800,"outcome":"ok",...}
The same file is copied in src/rag-service/obs.py (separate image); tests check the two stay identical.
"""
import json
import logging
import os
import sys
import traceback

SERVICE = os.getenv("K_SERVICE", "local")          # Cloud Run sets K_SERVICE to the service name
log = logging.getLogger("betterpaws")


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        msg = r.getMessage()
        if r.exc_info:   # a stack trace in an ERROR message is what Error Reporting groups
            msg += "\n" + "".join(traceback.format_exception(*r.exc_info))
        return json.dumps({"severity": r.levelname, "message": msg, "logger": r.name, "service": SERVICE,
                           **getattr(r, "fields", {})}, default=str)


def setup():
    """JSON logs on Cloud Run, plain text elsewhere. Also reformats uvicorn's own loggers (startup, errors)."""
    if os.getenv("LOG_FORMAT", "text") != "json":
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
    # Cloud Run already writes one request log per HTTP request (status, latency): no second access log
    logging.getLogger("uvicorn.access").disabled = True
    # one INFO line per outgoing HTTP call (chromadb, Vertex AI) is noise in production
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # chromadb 0.6 client: its posthog telemetry call fails with "capture() takes 1 positional argument" and logs
    # ERROR on every client start, although ANONYMIZED_TELEMETRY=FALSE; it is harmless and would trip the error alert
    logging.getLogger("chromadb.telemetry.product.posthog").setLevel(logging.CRITICAL)


def event(name: str, level: int = logging.INFO, **fields):
    """One structured event: `name` goes to jsonPayload.event, the keyword arguments to jsonPayload fields."""
    text = " ".join(f"{k}={v}" for k, v in fields.items() if v is not None)
    log.log(level, f"{name} {text}".strip(), extra={"fields": {"event": name, **fields}})
