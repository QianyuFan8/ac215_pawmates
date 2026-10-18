"""GET /api/messages/{id} (evidence view), database stubbed:  cd src/api-service && uv run pytest"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import observations

ROWS = {
    "m05": {"message_id": "m05", "submitted_at": "2026-09-22T22:12:00+00:00", "modality": "audio",
            "transcript": "Oh, she vomited again the other day.", "status": "needs_clarification", "reply_to": None,
            "has_audio": True},
    "msg_a1": {"message_id": "msg_a1", "submitted_at": "2026-10-18T03:38:18+00:00", "modality": "text",
               "transcript": "Yesterday", "status": "done", "reply_to": "m05", "has_audio": False},
}


def _client(monkeypatch):
    def fake_q(sql, params=None, one=False):
        row = ROWS.get(params[0])
        return dict(row) if row else None
    monkeypatch.setattr(observations, "q", fake_q)
    app = FastAPI()
    app.include_router(observations.router)    # only this router: main.py's startup touches storage
    return TestClient(app)


def test_voice_note_has_audio(monkeypatch):
    r = _client(monkeypatch).get("/api/messages/m05").json()
    assert r["has_audio"] and r["transcript"].startswith("Oh, she vomited") and "reply_to_transcript" not in r


def test_typed_reply_shows_the_message_it_answers(monkeypatch):
    r = _client(monkeypatch).get("/api/messages/msg_a1").json()
    assert not r["has_audio"] and r["transcript"] == "Yesterday"
    assert r["reply_to_transcript"] == "Oh, she vomited again the other day."


def test_unknown_message_is_404(monkeypatch):
    assert _client(monkeypatch).get("/api/messages/nope").status_code == 404
