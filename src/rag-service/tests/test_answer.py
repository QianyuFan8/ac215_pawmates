"""/answer without ChromaDB: retrieval is stubbed, the LLM call fails or is absent."""
from fastapi.testclient import TestClient

import app

HITS = [
    {"id": "a::000", "doc_id": "a", "title": "Hydration", "publisher": "X", "source_url": "https://x/a", "section": "Tips",
     "score": 0.75, "rerank": 5.0, "text": "Hydration - Tips\nOffer fresh water daily. Water fountains help cats drink more."},
    {"id": "b::001", "doc_id": "b", "title": "CKD", "publisher": "Y", "source_url": "https://y/b", "section": "Treatment",
     "score": 0.70, "rerank": 3.0, "text": "CKD - Treatment\nWet food adds water to the diet. Kidney diets reduce phosphate."},
    {"id": "c::002", "doc_id": "c", "title": "Stones", "publisher": "Z", "source_url": "https://z/c", "section": "Prevention",
     "score": 0.60, "rerank": 2.0, "text": "Stones - Prevention\nMore water dilutes urine."},
    {"id": "d::003", "doc_id": "d", "title": "Senior", "publisher": "W", "source_url": "https://w/d", "section": "Care",
     "score": 0.50, "rerank": 1.0, "text": "Senior - Care\nOlder cats need more vet visits."},
]


def _client(monkeypatch, key):
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [dict(h) for h in HITS])
    monkeypatch.setattr(app, "LLM_KEY", key)
    return TestClient(app.app)


def test_extractive_answer_lists_only_cited_sources(monkeypatch):
    r = _client(monkeypatch, "").post("/answer", json={"question": "How can my cat drink more water?"}).json()
    assert r["generator"] == "extractive" and r["sufficient"]
    assert [c["n"] for c in r["citations"]] == [1, 2, 3]            # passage 4 is not cited -> not listed


def test_llm_failure_falls_back_to_extractive(monkeypatch):
    def boom():
        raise RuntimeError("PermissionDenied: aiplatform.endpoints.predict")
    monkeypatch.setattr(app, "llm_api_key", boom)
    r = _client(monkeypatch, "adc").post("/answer", json={"question": "How can my cat drink more water?"}).json()
    assert r["generator"] == "extractive" and "PermissionDenied" in r["llm_error"]
    assert "[1]" in r["answer"] and r["citations"]


def test_llm_citations_renumbered_from_one(monkeypatch):
    from types import SimpleNamespace as NS
    import openai
    reply = "Offer water fountains [3]. Wet food adds water [2][3]. See your vet [9]."   # skips [1], cites [3] first
    completion = NS(choices=[NS(message=NS(content=reply))])
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(create=lambda **k: completion))))
    monkeypatch.setattr(app, "llm_api_key", lambda: "static-key")
    r = _client(monkeypatch, "static-key").post("/answer", json={"question": "How can my cat drink more water?"}).json()
    assert r["answer"] == "Offer water fountains [1]. Wet food adds water [2][1]. See your vet."
    assert [(c["n"], c["chunk_id"]) for c in r["citations"]] == [(1, "c::002"), (2, "b::001")]


def test_renumber_without_citations_keeps_text():
    assert app.renumber_citations("No markers here.", 3) == ("No markers here.", [])


def test_adc_mode_uses_google_token(monkeypatch):
    class Creds:
        valid, token = False, "ya29.test-token"

        def refresh(self, request):
            self.valid = True
    import google.auth
    monkeypatch.setattr(app, "LLM_KEY", "adc")
    monkeypatch.setattr(app, "_creds", None)
    monkeypatch.setattr(google.auth, "default", lambda scopes: (Creds(), "ac215-project"))
    assert app.llm_api_key() == "ya29.test-token"
    monkeypatch.setattr(app, "LLM_KEY", "static-key")
    assert app.llm_api_key() == "static-key"


def test_answer_reports_stage_timings(monkeypatch):
    r = _client(monkeypatch, "").post("/answer", json={"question": "How can my cat drink more water?"}).json()
    assert {"llm_ms", "total_ms"} <= set(r["timings"]) and r["latency_ms"] == r["timings"]["total_ms"]


def test_search_fills_stage_timings(monkeypatch):
    import retrieval
    import vectordb
    monkeypatch.setattr(vectordb, "query", lambda q, k, where=None, embedding=None: [])
    monkeypatch.setattr(retrieval, "bm25_search", lambda q, k, where=None: [])
    monkeypatch.setattr(retrieval, "reranker", lambda: None)
    tm = {}
    retrieval.search("water", mode="rerank", timings=tm)
    assert set(tm) == {"vector_ms", "bm25_ms", "rerank_ms"}


def test_reasoning_effort_sent_only_when_set(monkeypatch):
    from types import SimpleNamespace as NS
    import openai
    seen = []
    completion = NS(choices=[NS(message=NS(content="Offer water [1]."))])
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(
        create=lambda **k: seen.append(k) or completion))))
    monkeypatch.setattr(app, "llm_api_key", lambda: "static-key")
    for effort in ("minimal", ""):
        monkeypatch.setattr(app, "REASONING_EFFORT", effort)
        _client(monkeypatch, "static-key").post("/answer", json={"question": "How can my cat drink more water?"})
    assert seen[0]["reasoning_effort"] == "minimal" and "reasoning_effort" not in seen[1]
