"""rag-service's copy of the structured logger (obs.py; api-service checks the two files stay identical)
and the helpers the offline evaluation steps share (pipeline/common.py)."""
import json
import logging

import obs
from pipeline import common


def test_setup_json_mode_sends_one_json_object_per_line(monkeypatch, capsys):
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    monkeypatch.setenv("LOG_FORMAT", "json")
    try:
        obs.setup()
        assert logging.getLogger("uvicorn.access").disabled
        assert logging.getLogger("chromadb.telemetry.product.posthog").level == logging.CRITICAL
        obs.event("retrieve", latency_ms=12, hits=4, error=None)
        line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert line["event"] == "retrieve" and line["hits"] == 4 and line["message"] == "retrieve latency_ms=12 hits=4"
    finally:
        root.handlers[:] = saved_handlers             # put pytest's own log capture back
        root.setLevel(saved_level)
        logging.getLogger("uvicorn.access").disabled = False


def test_json_formatter_keeps_the_stack_trace():
    try:
        raise KeyError("missing")
    except KeyError:
        import sys
        rec = logging.LogRecord("betterpaws", logging.ERROR, __file__, 1, "unhandled", None, sys.exc_info())
    d = json.loads(obs.JsonFormatter().format(rec))
    assert d["severity"] == "ERROR" and "KeyError: 'missing'" in d["message"] and d["service"] == obs.SERVICE


def test_text_mode_is_the_default(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    root = logging.getLogger()
    before = root.handlers[:]
    obs.setup()
    assert all(not isinstance(h.formatter, obs.JsonFormatter) for h in root.handlers if h not in before)


def test_pipeline_helpers_write_logs_and_json(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ARTIFACTS", tmp_path)
    common.logger("retrieval-eval").info("hit@4=0.95")
    assert "hit@4=0.95" in (tmp_path / "logs" / "retrieval-eval.log").read_text()
    p = common.write_json(tmp_path / "eval" / "metrics.json", {"mrr": 0.8})
    assert json.loads(p.read_text()) == {"mrr": 0.8}
    assert common.now().endswith("+00:00")
