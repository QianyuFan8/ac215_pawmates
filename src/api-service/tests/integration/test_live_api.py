"""Integration tests against a RUNNING deployment (Cloud Run, or docker compose locally). Skipped unless API_URL is set:

    API_URL=$(gcloud run services describe bp-api --region us-central1 --format='value(status.url)') \
        uv run pytest tests/integration -v          # from src/api-service
    API_URL=http://localhost:8000 uv run pytest tests/integration -v

Read-only except POST /api/ask (adds a row to the chat log): nothing is added to the pet's record.
Under real sign-in (AUTH_MODE=google), set BETTERPAWS_DEMO_PASSWORD to exercise the shared demo login.
"""
import os

import httpx
import pytest

API = os.getenv("API_URL", "").rstrip("/")
# EXPECT_LLM=0: the offline stack (CI e2e job, `docker compose up` without a key) answers without Gemini
EXPECT_LLM = os.getenv("EXPECT_LLM", "1") == "1"
pytestmark = pytest.mark.skipif(not API, reason="set API_URL to the deployed API to run the integration tests")
TIMEOUT = 90          # the first call may wake bp-api and bp-rag from zero instances


_client: httpx.Client | None = None


def mode() -> str:
    r = httpx.get(API + "/api/auth/config", timeout=TIMEOUT)
    return r.json()["mode"] if r.status_code == 200 else "demo"       # deployments before sign-in had no such route


def client() -> httpx.Client:
    """One session for the whole run: signed in as the demo owner when the deployment requires sign-in."""
    global _client
    if _client is None:
        _client = httpx.Client(base_url=API, timeout=TIMEOUT)
        if mode() == "google":
            password = os.getenv("BETTERPAWS_DEMO_PASSWORD")
            if not password:
                _client.close()
                _client = None
                pytest.skip("set BETTERPAWS_DEMO_PASSWORD to run authenticated live checks")
            r = _client.post("/api/auth/password", json={"email": "demo_rita@betterpaws.com", "password": password})
            assert r.status_code == 200, f"demo sign-in failed: {r.status_code}"
    return _client


def get(path):
    return client().get(path)


def ask(question):
    return client().post("/api/ask", json={"question": question})


def test_health():
    r = get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True
    if EXPECT_LLM:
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
    if EXPECT_LLM:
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
    r = client().post("/api/ask", json={})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "question"]
    _, pet = _first_pet()
    assert get(f"/api/pets/{pet['pet_id']}/reports/rp_does_not_exist.pdf").status_code == 404
    assert get("/api/pets/p_does_not_exist/timeline").status_code == 404


def test_without_signing_in_nothing_but_public_routes_answer():
    if mode() != "google":
        pytest.skip("this deployment uses the demo user switcher (AUTH_MODE=demo)")
    anon = httpx.Client(base_url=API, timeout=TIMEOUT)
    assert anon.get("/api/me").status_code == 401
    assert anon.get("/api/me", headers={"X-User-Id": "u_rita"}).status_code == 401      # the demo header is ignored
    assert anon.get("/api/auth/config").json()["google_client_id"]


def test_interactive_docs_are_served():
    assert get("/docs").status_code == 200
    assert "/api/ask" in get("/openapi.json").json()["paths"]


# --------------------------------------------------------------------------------------------------
# Database-backed routes. The outage that prompted these returned 200 from /health and 500 from every
# route that opened a connection, so a deployment check has to touch the database, not just the process.
# All read-only: nothing below writes to a pet's record.
def test_ready_reports_the_database_and_the_schema():
    r = get("/health/ready")
    assert r.status_code == 200, (
        f"the deployment is not ready: {r.text[:300]}  "
        "(schema 'behind' means migrations are missing: deploy_cloudrun.sh migrate)")
    body = r.json()
    assert body["db"] == "ok" and body["schema"] == "current"


def test_groups_and_recommendations_come_from_the_database():
    r = get("/api/groups")
    assert r.status_code == 200, r.text
    groups = r.json()
    assert groups, "no support groups: 002_seed_groups.sql has not been applied"
    assert {"group_id", "name", "tags"} <= set(groups[0])

    rec = get("/api/groups/recommended")
    assert rec.status_code == 200, rec.text
    assert len(rec.json()) <= 3


def test_demo_user_switcher_lists_real_users_only():
    if mode() == "google":
        assert httpx.get(API + "/api/demo/users", timeout=TIMEOUT).status_code == 404
        return
    r = get("/api/demo/users")
    assert r.status_code == 200, r.text
    users = r.json()
    assert users, "no users to switch between"
    assert all("user_id" in u for u in users)


def test_pending_queue_is_reachable():
    _, pet = _first_pet()
    r = get(f"/api/pets/{pet['pet_id']}/pending")
    assert r.status_code == 200, r.text
    assert isinstance(r.json(), list)


def test_caregivers_are_listed_with_roles():
    _, pet = _first_pet()
    r = get(f"/api/pets/{pet['pet_id']}/caregivers")
    assert r.status_code == 200, r.text
    carers = r.json()
    assert carers, "a pet with no caregivers cannot be reached by anyone"
    assert any(c["role"] == "owner" for c in carers), "every pet needs exactly one owner"
    assert {"user_id", "role"} <= set(carers[0])


def test_messages_and_event_versions_resolve():
    _, pet = _first_pet()
    msgs = get(f"/api/pets/{pet['pet_id']}/messages")
    assert msgs.status_code == 200, msgs.text
    assert msgs.json(), "the pet has no notes: run the seed job"

    events = get(f"/api/pets/{pet['pet_id']}/timeline").json()
    if events:
        v = get(f"/api/pets/{pet['pet_id']}/events/{events[0]['event_id']}/versions")
        assert v.status_code == 200, v.text
        assert v.json()[0]["version"] == 1


def test_a_pet_nobody_cares_for_is_404_not_403():
    """Access is hidden, not refused: a pet id must not be probeable."""
    r = get("/api/pets/p_does_not_exist/timeline")
    assert r.status_code == 404, r.text


def test_newsletter_answers_even_when_the_feeds_are_down():
    r = get("/api/newsletter?zip=02115&radius=10")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "items" in body, body
