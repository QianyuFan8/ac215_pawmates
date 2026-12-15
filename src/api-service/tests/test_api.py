"""API endpoint tests: the real FastAPI app and routes, with the database, bp-rag and the agent stubbed (no network).
    cd src/api-service && uv run pytest tests/test_api.py
The same endpoints are tested against the deployed service in tests/integration/test_live_api.py."""
import logging
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app import llm
from app.main import app
from app.routers import misc, observations, pets

RAG_ANSWER = {"answer": "Offer fresh water daily [1].", "sufficient": True, "scope": None,
              "generator": "google/gemini-3.5-flash", "latency_ms": 2800,
              "citations": [{"n": 1, "title": "Hydration", "publisher": "Cornell", "url": "https://x/h",
                             "section": "Tips", "score": 0.7, "rerank": 4.2, "chunk_id": "cornell_hydration::001"}],
              "timings": {"vector_ms": 70, "bm25_ms": 80, "rerank_ms": 1300, "llm_ms": 1350, "total_ms": 2800}}


@pytest.fixture
def client(monkeypatch, caregivers):
    """TestClient without `with`: the startup hook (bucket check) does not run, so no storage is touched.
    The caller is Rita, owner of p_mimi (tests/conftest.py)."""
    writes = []
    fake_q = lambda sql, params=(), one=False: writes.append((sql, params)) or (None if one else [])  # noqa: E731
    monkeypatch.setattr(misc, "q", fake_q)
    monkeypatch.setattr(pets, "q", fake_q)
    monkeypatch.setattr(misc, "id_token_headers", lambda url: {})
    caregivers.as_user(app)
    c = TestClient(app)
    c.caregivers = caregivers
    c.writes = writes
    return c


def _rag(monkeypatch, result):
    def post(url, json=None, headers=None, timeout=None):
        if isinstance(result, Exception):
            raise result
        return httpx.Response(200, json=result, request=httpx.Request("POST", url))
    monkeypatch.setattr(misc.httpx, "post", post)


# ---------------- /health, OpenAPI ----------------
def test_health_reports_llm_mode(client, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    assert client.get("/health").json() == {"ok": True, "llm": "configured"}
    monkeypatch.setattr(llm, "available", lambda: False)
    assert client.get("/health").json()["llm"] == "rule-based fallback"


def test_openapi_documents_every_public_endpoint(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in ("/health", "/api/me", "/api/ask", "/api/pets", "/api/pets/{pet_id}", "/api/pets/{pet_id}/caregivers",
              "/api/pets/{pet_id}/invites", "/api/invites/accept",
              "/api/pets/{pet_id}/observations/text", "/api/pets/{pet_id}/observations/audio", "/api/pets/{pet_id}/pending",
              "/api/pets/{pet_id}/pending/{pending_id}", "/api/pets/{pet_id}/timeline", "/api/pets/{pet_id}/reports",
              "/api/pets/{pet_id}/reports/{report_id}.pdf", "/api/groups", "/api/newsletter",
              "/api/conversations", "/api/conversations/{conversation_id}",
              "/api/conversations/{conversation_id}/turns"):
        assert p in paths, p
    assert client.get("/docs").status_code == 200


# ---------------- POST /api/ask ----------------
def test_ask_returns_the_cited_answer_and_logs_the_turn(client, monkeypatch, caplog):
    _rag(monkeypatch, RAG_ANSWER)
    with caplog.at_level(logging.INFO, logger="betterpaws"):
        r = client.post("/api/ask", json={"question": "How can I get my cat to drink more water?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"].endswith("[1].") and body["citations"][0]["n"] == 1 and body["timings"]["total_ms"] == 2800
    assert any("INSERT INTO chat_turns" in sql for sql, _ in client.writes)            # the chat log row
    ev = [x.fields for x in caplog.records if getattr(x, "fields", {}).get("event") == "ask"][-1]
    assert ev["outcome"] == "ok" and ev["citations"] == 1 and ev["rag_ms"] == 2800      # the monitoring event


def test_ask_timeout_is_504_with_a_readable_message(client, monkeypatch):
    _rag(monkeypatch, httpx.ReadTimeout("slow"))
    r = client.post("/api/ask", json={"question": "water?"})
    assert r.status_code == 504 and "did not answer in time" in r.json()["detail"]


def test_ask_when_rag_is_down_is_503(client, monkeypatch):
    _rag(monkeypatch, httpx.ConnectError("refused"))
    r = client.post("/api/ask", json={"question": "water?"})
    assert r.status_code == 503 and "unavailable" in r.json()["detail"]


def test_ask_waits_long_enough_for_a_cold_rag(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(misc.httpx, "post", lambda url, json=None, headers=None, timeout=None: seen.update(t=timeout)
                        or httpx.Response(200, json=RAG_ANSWER, request=httpx.Request("POST", url)))
    client.post("/api/ask", json={"question": "water?"})
    assert seen["t"] >= 30          # a cold bp-rag on Cloud Run needs ~20 s before it answers


def test_ask_without_conversation_starts_one_in_the_same_write(client, monkeypatch):
    _rag(monkeypatch, RAG_ANSWER)
    r = client.post("/api/ask", json={"question": "How can I get my cat to drink more water?"})
    cid = r.json()["conversation_id"]
    assert r.status_code == 200 and cid.startswith("c_")
    sql, params = next((s, p) for s, p in client.writes if "INSERT INTO chat_turns" in s)
    assert "INSERT INTO conversations" in sql                       # one atomic statement
    assert params[0] == cid and params[1] == "u_rita" and params[2] == "How can I get my cat to drink more water?"


def test_ask_continues_an_owned_conversation(client, monkeypatch):
    _rag(monkeypatch, RAG_ANSWER)
    real = misc.q
    monkeypatch.setattr(misc, "q", lambda sql, params=(), one=False: {"?column?": 1}
                        if "SELECT 1 FROM conversations" in sql else real(sql, params, one))
    r = client.post("/api/ask", json={"question": "water?", "conversation_id": "c_mine"})
    assert r.status_code == 200 and r.json()["conversation_id"] == "c_mine"
    assert next(p for s, p in client.writes if "INSERT INTO chat_turns" in s)[0] == "c_mine"


def test_ask_in_someone_elses_conversation_is_404_and_skips_rag(client, monkeypatch):
    called = []
    monkeypatch.setattr(misc.httpx, "post", lambda *a, **k: called.append(1))
    r = client.post("/api/ask", json={"question": "water?", "conversation_id": "c_not_mine"})   # fake q: no row
    assert r.status_code == 404 and not called
    assert not any("INSERT" in sql for sql, _ in client.writes)


def test_failed_ask_writes_no_conversation(client, monkeypatch):
    _rag(monkeypatch, httpx.ConnectError("refused"))
    client.post("/api/ask", json={"question": "water?"})
    assert not any("INSERT" in sql for sql, _ in client.writes)


def test_turns_of_an_unknown_conversation_is_404(client):
    assert client.get("/api/conversations/c_nope/turns").status_code == 404
    assert client.delete("/api/conversations/c_nope").status_code == 404


def test_turns_come_back_oldest_first(client, monkeypatch):
    rows = [{"turn_id": 9}, {"turn_id": 8}]                          # the query reads newest first
    monkeypatch.setattr(misc, "q", lambda sql, params=(), one=False: {"?column?": 1} if one else rows)
    assert [t["turn_id"] for t in client.get("/api/conversations/c_mine/turns").json()] == [8, 9]


def _pet_db(monkeypatch, client):
    """misc.q answering the pet and events reads of pet_context; everything else goes to the fixture's fake."""
    from datetime import datetime, timezone
    real = misc.q
    pet = {"name": "Mimi", "species": "cat", "breed": "DSH", "sex": "female spayed", "birth_date": date(2013, 3, 1),
           "conditions": [{"name": "Chronic kidney disease", "code": "CKD", "stage_note": "IRIS stage 2"}],
           "care_plan": ["Renal diet", "Subcutaneous fluids 100 mL every other evening"]}
    ev = [{"event_type": "appetite", "occurred_start": datetime(2026, 9, 30, 12, tzinfo=timezone.utc),
           "attributes": {"fraction_eaten": 0.9, "meal": "breakfast", "trend": "improved"}}]

    def fake(sql, params=(), one=False):
        if "FROM pets WHERE pet_id" in sql:
            return pet
        if "count(*)" in sql:
            return {"n": 7}
        if "FROM events" in sql:
            assert "status='confirmed'" in sql                     # retracted events never reach the prompt
            return ev
        return real(sql, params, one)
    monkeypatch.setattr(misc, "q", fake)


def test_ask_with_a_pet_sends_only_that_pets_record(client, monkeypatch):
    _pet_db(monkeypatch, client)
    seen = {}
    monkeypatch.setattr(misc.httpx, "post", lambda url, json=None, headers=None, timeout=None: seen.update(j=json)
                        or httpx.Response(200, json={**RAG_ANSWER, "personalized": True}, request=httpx.Request("POST", url)))
    r = client.post("/api/ask", json={"question": "How is her appetite?", "pet_id": "p_mimi"})
    assert r.status_code == 200 and r.json()["personalized"] is True
    pet = seen["j"]["pet"]
    assert pet["name"] == "Mimi" and pet["conditions"] == ["Chronic kidney disease (IRIS stage 2)"]
    assert pet["care_plan"][1].startswith("Subcutaneous fluids") and pet["observations_total"] == 7
    assert pet["observations"] == [{"date": "2026-09-30", "type": "appetite",
                                    "detail": "ate ~90% (breakfast); trend improved"}]
    assert isinstance(pet["age_years"], int) and pet["age_years"] >= 13
    assert "Rita" not in str(seen["j"]) and "u_rita" not in str(seen["j"])   # no caregiver identities


def test_ask_about_a_pet_the_user_cannot_see_is_404_and_skips_rag(client, monkeypatch):
    called = []
    monkeypatch.setattr(misc.httpx, "post", lambda *a, **k: called.append(1))
    r = client.post("/api/ask", json={"question": "How is he?", "pet_id": "p_someone_else"})
    assert r.status_code == 404 and not called
    assert not any("FROM events" in sql for sql, _ in client.writes)


def test_ask_without_a_pet_sends_no_record(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(misc.httpx, "post", lambda url, json=None, headers=None, timeout=None: seen.update(j=json)
                        or httpx.Response(200, json=RAG_ANSWER, request=httpx.Request("POST", url)))
    client.post("/api/ask", json={"question": "water?"})
    assert "pet" not in seen["j"]


def test_ask_without_question_is_422(client):
    r = client.post("/api/ask", json={})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "question"]


# ---------------- POST /api/observations/text ----------------
def test_text_note_runs_the_agent_and_returns_its_decision(client, monkeypatch, caplog):
    saved, statuses, seen = [], [], {}
    monkeypatch.setattr(observations, "save_message", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(observations, "q", lambda sql, params=(), one=False: statuses.append(params) or (None if one else []))
    monkeypatch.setattr(observations.pipeline, "process_message", lambda store, msg: seen.update(msg) or {
        "message_id": msg["message_id"], "status": "needs_clarification", "extraction": {"_meta": {}},
        "items": [{"decision": "clarify", "reason": ["ambiguous_time"], "question": "Which day did this happen?",
                   "pending_id": 7}]})
    with caplog.at_level(logging.INFO, logger="betterpaws"):
        r = client.post("/api/pets/p_mimi/observations/text", json={"text": "She threw up the other day."})
    body = r.json()
    assert r.status_code == 200 and body["transcript"] == "She threw up the other day."
    assert body["status"] == "needs_clarification" and body["items"][0]["question"] == "Which day did this happen?"
    assert "extraction" not in body                                   # internal details stay out of the API
    assert saved and saved[0][4] == "She threw up the other day." and statuses[-1][0] == "needs_clarification"
    assert seen["pet_id"] == "p_mimi" and seen["user_id"] == "u_rita"          # the note is the caller's, about this pet
    events = {x.fields["event"]: x.fields for x in caplog.records if hasattr(x, "fields")}
    assert events["agent_decision"]["decision"] == "clarify" and events["observation"]["extractor"] == "llm"


def test_text_note_without_text_is_422(client):
    assert client.post("/api/pets/p_mimi/observations/text", json={}).status_code == 422


# ---------------- pending, reports ----------------
def test_resolving_an_unknown_pending_item_is_404(client, monkeypatch):
    monkeypatch.setattr(observations.store, "get_pending", lambda pid: None)
    r = client.post("/api/pets/p_mimi/pending/999", json={"choice": "discard"})
    assert r.status_code == 404 and r.json()["detail"] == "no open pending action"


def test_report_for_a_period(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(pets.report, "build", lambda pet, start, end: seen.update(pet=pet, start=start, end=end) or {
        "report_id": "rp_1", "markdown": "# Mimi", "evidence": {}, "pdf_key": "reports/pets/p_mimi/rp_1.pdf"})
    r = client.post("/api/pets/p_mimi/reports", json={"start": "2026-09-21", "end": "2026-10-01"})
    assert r.status_code == 200 and r.json()["report_id"] == "rp_1"
    assert seen == {"pet": "p_mimi", "start": date(2026, 9, 21), "end": date(2026, 10, 1)}


def test_report_with_a_bad_date_is_422(client):
    assert client.post("/api/pets/p_mimi/reports", json={"start": "last week", "end": "2026-10-01"}).status_code == 422


def test_a_report_range_that_runs_backwards_is_refused_and_nothing_is_built(client, monkeypatch):
    built = []
    monkeypatch.setattr(pets.report, "build", lambda pet, start, end: built.append((start, end)) or {"report_id": "rp_1"})
    r = client.post("/api/pets/p_mimi/reports", json={"start": "2026-10-02", "end": "2026-10-01"})
    assert r.status_code == 422 and r.json()["detail"] == "The start date must be on or before the end date."
    assert built == []
    assert client.post("/api/pets/p_mimi/reports", json={"start": "2026-10-01", "end": "2026-10-01"}).status_code == 200
    assert built == [(date(2026, 10, 1), date(2026, 10, 1))]                          # a single day is a valid range


def test_unknown_report_pdf_is_404(client):
    assert client.get("/api/pets/p_mimi/reports/rp_nope.pdf").status_code == 404


# ---------------- pet details: sex and the vet's care plan ----------------
def test_adding_a_pet_stores_sex_and_care_plan(client, monkeypatch):
    rows = []

    class Tx:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=()):
            rows.append((sql, params))
    monkeypatch.setattr(pets, "tx", Tx)
    r = client.post("/api/pets", json={"name": "Tom", "sex": " male (neutered) ", "care_plan": ["Renal diet", "  ", "Fluids 100 mL"]})
    assert r.status_code == 201
    params = rows[0][1]
    assert params[5] == "male (neutered)" and params[8].obj == ["Renal diet", "Fluids 100 mL"]


def test_editing_a_pet_changes_only_the_fields_sent(client):
    r = client.patch("/api/pets/p_mimi", json={"sex": "female (spayed)", "care_plan": ["Renal diet", ""]})
    assert r.status_code == 200
    sql, params = next(w for w in client.writes if w[0].startswith("UPDATE pets"))
    assert sql == "UPDATE pets SET sex=%s, care_plan=%s WHERE pet_id=%s"
    assert params[0] == "female (spayed)" and params[1].obj == ["Renal diet"] and params[2] == "p_mimi"


def test_editing_condition_names_keeps_existing_details_and_accepts_custom_names(client, monkeypatch):
    existing = {"code": "FCKD", "name": "chronic kidney disease", "stage_note": "IRIS stage 2"}
    original_q = pets.q

    def fake_q(sql, params=(), one=False):
        if sql.startswith("SELECT conditions"):
            return {"conditions": [existing]}
        return original_q(sql, params, one)

    monkeypatch.setattr(pets, "q", fake_q)
    r = client.patch("/api/pets/p_mimi", json={
        "condition_names": [" Chronic Kidney Disease ", "FCKD", "FHT", "", "Food sensitivity", "food sensitivity"],
    })
    assert r.status_code == 200
    _, params = next(w for w in client.writes if w[0].startswith("UPDATE pets"))
    assert params[0].obj == [existing, {"code": "FHT", "name": "hyperthyroidism"}, {"name": "Food sensitivity"}]

    client.writes.clear()
    assert client.patch("/api/pets/p_mimi", json={"condition_names": []}).status_code == 200
    _, params = next(w for w in client.writes if w[0].startswith("UPDATE pets"))
    assert params[0].obj == []


def test_clearing_and_validating_pet_details(client):
    client.patch("/api/pets/p_mimi", json={"breed": None, "care_plan": []})
    sql, params = next(w for w in client.writes if w[0].startswith("UPDATE pets"))
    assert params[0] is None and params[1].obj == []
    assert client.patch("/api/pets/p_mimi", json={"name": "  "}).status_code == 422
    assert client.patch("/api/pets/p_mimi", json={"care_plan": ["x"] * 13}).status_code == 422
    assert client.patch("/api/pets/p_mimi", json={"care_plan": ["x" * 201]}).status_code == 422
    assert client.patch("/api/pets/p_mimi", json={"condition_codes": ["NOPE"]}).status_code == 422


# ---------------- newsletter: publisher logos ----------------
def _png(px):
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (px, px), "red").save(buf, "PNG")
    return buf.getvalue()


def test_news_domain_is_the_bare_host_or_nothing():
    assert misc.news_domain("https://www.cbsnews.com") == "cbsnews.com"
    assert misc.news_domain("https://patch.com/x") == "patch.com"
    for bad in (None, "", "https://localhost", "http://169.254.169.254/", "https://10.0.0.1", "not a url"):
        assert misc.news_domain(bad) is None, bad


def test_news_logo_fetches_only_from_the_logo_service_and_caches(client, monkeypatch):
    calls = []

    def get(url, timeout=None, follow_redirects=None):
        calls.append(url)
        return httpx.Response(200, content=_png(128), headers={"content-type": "image/png"}, request=httpx.Request("GET", url))
    monkeypatch.setattr(misc.httpx, "get", get)
    monkeypatch.setattr(misc, "_logos", {})
    r = client.get("/api/newsletter/logo?domain=www.CBSnews.com")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and "max-age=604800" in r.headers["cache-control"]
    assert client.get("/api/newsletter/logo?domain=cbsnews.com").status_code == 200
    assert calls == ["https://www.google.com/s2/favicons?sz=128&domain=cbsnews.com"]      # once, one fixed host


def test_news_logo_is_404_when_missing_or_too_small_and_422_for_a_non_domain(client, monkeypatch):
    sizes = {"tiny.com": _png(16)}

    def get(url, timeout=None, follow_redirects=None):
        d = url.rsplit("=", 1)[1]
        if d in sizes:
            return httpx.Response(200, content=sizes[d], request=httpx.Request("GET", url))
        return httpx.Response(404, content=_png(16), request=httpx.Request("GET", url))
    monkeypatch.setattr(misc.httpx, "get", get)
    monkeypatch.setattr(misc, "_logos", {})
    assert client.get("/api/newsletter/logo?domain=tiny.com").status_code == 404
    assert client.get("/api/newsletter/logo?domain=nothing-here.com").status_code == 404
    for bad in ("localhost", "169.254.169.254", "a.com/../x", "http://a.com"):
        assert client.get("/api/newsletter/logo", params={"domain": bad}).status_code == 422, bad


# ---------------- newsletter: locate (point -> ZIP) ----------------
def test_geo_zip_rounds_the_point_before_asking_the_census_geocoder(client, monkeypatch):
    seen = {}

    def get(url, timeout=None, params=None):
        seen.update(url=url, params=params)
        return httpx.Response(200, request=httpx.Request("GET", url), json={"result": {"geographies": {
            misc.GEO_LAYER: [{"ZCTA5": "02108", "GEOID": "02108"}]}}})
    monkeypatch.setattr(misc.httpx, "get", get)
    r = client.get("/api/geo/zip?lat=42.360082&lon=-71.058880")
    assert r.status_code == 200 and r.json() == {"zip": "02108"}
    assert seen["url"] == misc.GEO_URL
    assert (seen["params"]["y"], seen["params"]["x"]) == (42.36, -71.06)      # about 1 km, not the exact spot


def test_geo_zip_outside_the_us_is_404_a_failed_lookup_502_a_bad_point_422(client, monkeypatch):
    def empty(url, timeout=None, params=None):
        return httpx.Response(200, request=httpx.Request("GET", url), json={"result": {"geographies": {misc.GEO_LAYER: []}}})
    monkeypatch.setattr(misc.httpx, "get", empty)
    assert client.get("/api/geo/zip?lat=48.85&lon=2.35").status_code == 404

    def down(url, timeout=None, params=None):
        raise httpx.ConnectTimeout("timed out")
    monkeypatch.setattr(misc.httpx, "get", down)
    r = client.get("/api/geo/zip?lat=42.36&lon=-71.06")
    assert r.status_code == 502 and "ZIP" in r.json()["detail"]
    assert client.get("/api/geo/zip?lat=95&lon=0").status_code == 422
    assert client.get("/api/geo/zip?lat=42.36").status_code == 422


# ---------------- newsletter: Bing News when Google News is rate-limited ----------------
BING_RSS = """<?xml version="1.0" encoding="utf-8"?><rss version="2.0" xmlns:News="https://www.bing.com/news/search?q=x&amp;format=rss">
<channel><title>x</title>
<item><title>Animal Rescue League of Boston hosts Home for the Holidays event</title>
<link>http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;aid=&amp;tid=abc&amp;url=https%3a%2f%2fwww.wcvb.com%2farticle%2farl-holidays%2f1&amp;c=1</link>
<description>Dedham shelter celebrates pets.</description><pubDate>Mon, 30 Nov 2026 09:31:00 GMT</pubDate>
<News:Source>WCVB Channel 5 on MSN</News:Source><News:Image>http://www.bing.com/th?id=ONUT.3xd2Txje8zABa2hLnXpN0A&amp;pid=News</News:Image></item>
<item><title>No picture, odd link</title><link>javascript:alert(1)</link><pubDate>Mon, 30 Nov 2026 09:31:00 GMT</pubDate>
<News:Source>Somewhere</News:Source><News:Image>http://www.bing.com/th?id=../../etc&amp;pid=News</News:Image></item>
</channel></rss>"""


def test_bing_items_link_the_article_and_its_outlet():
    import xml.etree.ElementTree as ET
    a, b = misc._bing_items(ET.fromstring(BING_RSS), "animal shelter Boston MA", "local")
    assert a["link"] == "https://www.wcvb.com/article/arl-holidays/1"                 # the article, not Bing's click URL
    assert a["source"] == "WCVB Channel 5 on MSN" and a["logo"] == "/api/newsletter/logo?domain=wcvb.com"
    assert a["via"] == "bing" and "image" not in a                                  # Bing's pictures are not reliable
    assert a["description"] == "Dedham shelter celebrates pets." and a["domain"] == "wcvb.com" and a["kind"] == "local"
    assert b["logo"] is None and b["link"] == "javascript:alert(1)"                 # kept as text, never fetched


def test_news_falls_back_to_bing_and_stops_waiting_on_a_rate_limited_google(monkeypatch):
    calls = []

    def get(url, timeout=None, follow_redirects=None):
        calls.append(url.split("/")[2])
        req = httpx.Request("GET", url)
        if "zippopotam" in url:
            return httpx.Response(200, request=req, json={"places": [{"place name": "Boston", "state abbreviation": "MA", "state": "Massachusetts"}]})
        if "news.google.com" in url:
            raise httpx.ReadTimeout("The read operation timed out")
        return httpx.Response(200, request=req, text=BING_RSS)
    monkeypatch.setattr(misc.httpx, "get", get)
    _, items = misc._fetch_news("02115", "city")
    assert calls.count("news.google.com") == 1                    # one timeout, then straight to Bing
    assert calls.count("www.bing.com") == len(misc.news_queries("Boston", "MA", "Massachusetts", "city"))
    assert items and items[0]["via"] == "bing" and items[0]["logo"]


def test_news_uses_google_when_it_answers(monkeypatch):
    google = """<rss><channel><item><title>Shelter news</title><link>https://news.google.com/rss/articles/x</link>
      <pubDate>Mon, 30 Nov 2026 09:31:00 GMT</pubDate><source url="https://www.cbsnews.com">CBS News</source></item></channel></rss>"""
    calls = []

    def get(url, timeout=None, follow_redirects=None):
        calls.append(url.split("/")[2])
        req = httpx.Request("GET", url)
        if "zippopotam" in url:
            return httpx.Response(200, request=req, json={"places": [{"place name": "Boston", "state abbreviation": "MA", "state": "Massachusetts"}]})
        return httpx.Response(200, request=req, text=google)
    monkeypatch.setattr(misc.httpx, "get", get)
    _, items = misc._fetch_news("02115", "city")
    assert "www.bing.com" not in calls and items[0]["via"] == "google"
