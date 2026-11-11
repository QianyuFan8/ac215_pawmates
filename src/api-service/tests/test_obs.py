"""Structured logs for Cloud Logging (app/obs.py) and the error middleware."""
import json
import logging
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import obs

ROOT = Path(__file__).resolve().parents[3]


def _json_line(record_kwargs):
    rec = logging.LogRecord("betterpaws", logging.INFO, __file__, 1, "ask latency_ms=10", None, None)
    rec.fields = record_kwargs
    return json.loads(obs.JsonFormatter().format(rec))


def test_json_line_has_severity_message_and_fields():
    d = _json_line({"event": "ask", "latency_ms": 10, "outcome": "ok"})
    assert d["severity"] == "INFO" and d["message"] == "ask latency_ms=10"
    assert d["event"] == "ask" and d["latency_ms"] == 10 and d["outcome"] == "ok"


def test_exception_stack_trace_goes_into_the_message():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        rec = logging.LogRecord("betterpaws", logging.ERROR, __file__, 1, "unhandled error", None, sys.exc_info())
    d = json.loads(obs.JsonFormatter().format(rec))
    assert d["severity"] == "ERROR" and "Traceback" in d["message"] and "ValueError: boom" in d["message"]


def test_event_carries_fields(caplog):
    with caplog.at_level(logging.INFO, logger="betterpaws"):
        obs.event("agent_decision", decision="new", extractor="llm")
    r = caplog.records[-1]
    assert r.fields == {"event": "agent_decision", "decision": "new", "extractor": "llm"}
    assert r.getMessage() == "agent_decision decision=new extractor=llm"


def test_rag_copy_is_identical():
    assert (ROOT / "src/rag-service/obs.py").read_text() == (ROOT / "src/api-service/app/obs.py").read_text()


def test_server_errors_are_logged_with_the_route_template(caplog):
    from app.main import app

    @app.get("/api/_test_boom/{item_id}")
    def boom(item_id: str):
        raise HTTPException(503, "down")

    with caplog.at_level(logging.INFO, logger="betterpaws"):
        r = TestClient(app).get("/api/_test_boom/abc123")
    assert r.status_code == 503
    ev = [x.fields for x in caplog.records if getattr(x, "fields", {}).get("event") == "server_error"]
    assert ev and ev[-1]["route"] == "/api/_test_boom/{item_id}" and ev[-1]["status"] == 503
