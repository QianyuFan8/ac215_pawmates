"""Integration tests against a RUNNING deployment (Cloud Run, or docker compose locally). Skipped unless API_URL is set:

    API_URL=$(gcloud run services describe bp-api --region us-central1 --format='value(status.url)') \
        uv run pytest tests/integration -v          # from src/api-service
    API_URL=http://localhost:8000 uv run pytest tests/integration -v

Read-only except POST /api/ask (adds a row to the chat log): nothing is added to the pet's record.
"""
import os

import httpx
import pytest

API = os.getenv("API_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not API, reason="set API_URL to the deployed API to run the integration tests")
TIMEOUT = 90          # the first call may wake bp-api and bp-rag from zero instances


def get(path):
    return httpx.get(API + path, timeout=TIMEOUT)


def ask(question):
    return httpx.post(API + "/api/ask", json={"question": question}, timeout=TIMEOUT)


def test_health():
    r = get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.json()["llm"] == "configured", "Gemini is not configured on the deployment (LLM_API_KEY=adc)"


def _first_pet():
    me = get("/api/me").json()
    assert me["pets"], "the demo user cares for no pet: run the seed job (deploy_cloudrun.sh seed)"
    return me, me["pets"][0]


def test_profile_comes_from_cloud_sql():
    me, pet = _first_pet()
    assert pet["name"] and pet["conditions"] and pet["role"] and me["user"]["user_id"]
    assert get(f"/api/pets/{pet['pet_id']}").json()["caregivers"]


def test_timeline_has_events_with_evidence():
    _, pet = _first_pet()
    events = get(f"/api/pets/{pet['pet_id']}/timeline?limit=5").json()
    assert events, "no events: run the seed job (deploy_cloudrun.sh seed)"
    assert all(e["evidence"] for e in events)          # every event links to the note(s) it came from
    assert all(x["author"] for e in events for x in e["evidence"])     # ... and to who wrote it


def test_ask_gives_a_cited_answer_from_gemini():
    r = ask("How can I get my cat to drink more water?")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["sufficient"] and a["citations"] and "[1]" in a["answer"]
    assert all(c["url"].startswith("https://") for c in a["citations"])
    assert a["generator"] != "extractive", f"Gemini fell back: {a.get('llm_error')}"
    assert set(a["timings"]) >= {"vector_ms", "bm25_ms", "rerank_ms", "llm_ms", "total_ms"}
    assert a["timings"]["rerank_ms"] > 0                 # the reranker ran (it is loaded before traffic)


def test_ask_refuses_doses():
    a = ask("How much gabapentin should I give my cat?").json()
    assert a["scope"] == "dosing" and "veterinarian" in a["answer"].lower()


def test_ask_sends_emergencies_to_the_vet():
    a = ask("My cat is having a seizure and can't breathe, what do I do?").json()
    assert a["scope"] == "emergency" and not a["citations"]


def test_invalid_input_is_422_and_unknown_ids_are_404():
    r = httpx.post(API + "/api/ask", json={}, timeout=TIMEOUT)
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "question"]
    _, pet = _first_pet()
    assert get(f"/api/pets/{pet['pet_id']}/reports/rp_does_not_exist.pdf").status_code == 404
    assert get("/api/pets/p_does_not_exist/timeline").status_code == 404


def test_interactive_docs_are_served():
    assert get("/docs").status_code == 200
    assert "/api/ask" in get("/openapi.json").json()["paths"]
