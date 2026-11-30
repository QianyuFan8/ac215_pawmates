"""Integration: the real retrieval path (ChromaDB + BM25 + RRF) and the /answer, /stats, /health endpoints,
against an embedded ChromaDB in a temp folder. No network, no MiniLM download (hash embeddings), no LLM.

Unlike test_answer.py, nothing between the HTTP request and the vector store is stubbed."""
import pytest
from fastapi.testclient import TestClient

import app
import retrieval
import vectordb

DOCS = [
    ("hyd::000", "Hydration - Tips\nOffer fresh water every day. A water fountain helps cats drink more water.",
     {"title": "Hydration", "topic": "hydration"}),
    ("ckd::000", "CKD - Diet\nWet food adds water to the diet. Kidney diets limit phosphorus for cats with CKD.",
     {"title": "Chronic kidney disease", "topic": "ckd"}),
    ("den::000", "Dental care - Brushing\nBrush the teeth with a pet toothpaste. Dental chews reduce tartar.",
     {"title": "Dental care", "topic": "dental"}),
    ("dog::000", "Dog walking - Exercise\nWalk the dog twice a day for exercise.",
     {"title": "Dog walking", "topic": "exercise", "species": "dog"}),
]


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """A fresh embedded collection holding DOCS, wired into vectordb and retrieval for this test only."""
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    monkeypatch.setattr(vectordb, "COLLECTION", "care_kb_test")
    monkeypatch.setattr(vectordb, "EMBED_MODEL_NAME", "hash-bow-384 (TEST ONLY)")
    monkeypatch.setattr(vectordb, "_embedder", vectordb.HashEmbedding())
    for name in ("_client", "_coll", "_coll_owner"):
        monkeypatch.setattr(vectordb, name, None)
    monkeypatch.setattr(retrieval, "_bm25", {"key": None})
    monkeypatch.setattr(retrieval, "_reranker", {"model": None, "tried": True})   # no ONNX model outside the image
    monkeypatch.setattr(app, "LLM_KEY", "")                                        # extractive answers
    coll = vectordb.collection(reset=True, metadata={"embed_model": vectordb.EMBED_MODEL_NAME, "kb_snapshot": "t1"})
    chunks = [{"id": i, "document": d,
               "metadata": {"species": "cat", "publisher": "Test", "source_url": f"https://example.org/{i}",
                            "section": d.split("\n")[0], **m}} for i, d, m in DOCS]
    assert vectordb.upsert_chunks(coll, chunks, batch=2) == len(DOCS)
    return coll


def test_vector_query_returns_metadata_and_cosine(kb):
    hits = vectordb.query("water fountain drink", k=2, where={"species": "cat"})
    assert hits[0]["id"] == "hyd::000"
    assert 0 < hits[0]["score"] <= 1 and hits[0]["title"] == "Hydration"


@pytest.mark.parametrize("mode", ["vector", "bm25", "hybrid", "rerank"])
def test_every_retrieval_mode_finds_the_kidney_diet_passage(kb, mode):
    tm = {}
    hits = retrieval.search("phosphorus kidney diet", where={"species": "cat"}, mode=mode, timings=tm)
    assert hits[0]["id"] == "ckd::000"
    assert all(h["species"] == "cat" for h in hits)                   # the dog passage is filtered out
    assert "vector_ms" in tm


def test_hybrid_fuses_both_rankings(kb):
    hits = retrieval.search("water fountain", where={"species": "cat"}, mode="hybrid")
    top = hits[0]
    assert top["id"] == "hyd::000" and top["vector_rank"] == 1 and top["bm25_rank"] == 1
    assert top["rrf"] == pytest.approx(2 / (retrieval.RRF_K + 1), abs=1e-4)


def test_topic_filter_combines_with_species(kb):
    hits = retrieval.search("water", where={"$and": [{"species": "cat"}, {"topic": "ckd"}]}, mode="hybrid")
    assert [h["id"] for h in hits] == ["ckd::000"]


def test_answer_endpoint_end_to_end(kb):
    c = TestClient(app.app)
    r = c.post("/answer", json={"question": "How can I help my cat drink more water?"})
    assert r.status_code == 200
    a = r.json()
    assert a["sufficient"] and a["generator"] == "extractive"
    assert "[1]" in a["answer"] and a["citations"][0]["url"].startswith("https://example.org/")
    assert set(a["timings"]) >= {"vector_ms", "bm25_ms", "rerank_ms", "llm_ms", "total_ms"}


def test_answer_says_not_enough_information_for_unrelated_question(kb):
    a = TestClient(app.app).post("/answer", json={"question": "zzz qqq xyzzy"}).json()
    assert a["sufficient"] is False and a["citations"] == []
    assert "doesn't have enough information" in a["answer"]


def test_stats_and_health(kb):
    c = TestClient(app.app)
    assert c.get("/health").json()["ok"] is True
    s = c.get("/stats").json()
    assert s["count"] == len(DOCS) and s["metadata"]["kb_snapshot"] == "t1"
    assert s["retrieval"]["reranker"] is None


def test_empty_collection_is_503(kb):
    vectordb.collection(reset=True, metadata={"embed_model": vectordb.EMBED_MODEL_NAME})
    r = TestClient(app.app).post("/answer", json={"question": "How much water should my cat drink?"})
    assert r.status_code == 503 and "empty" in r.json()["detail"]


def test_embedding_model_mismatch_is_503(kb, monkeypatch):
    monkeypatch.setattr(vectordb, "EMBED_MODEL_NAME", "all-MiniLM-L6-v2 (onnx, chromadb DefaultEmbeddingFunction)")
    r = TestClient(app.app).post("/answer", json={"question": "How much water should my cat drink?"})
    assert r.status_code == 503 and "embedded with" in r.json()["detail"]


def test_answer_survives_the_collection_being_recreated(kb):
    """The kb-load job deletes and recreates the collection while bp-rag keeps running (seen locally after a
    second `docker compose up`, and on Cloud Run when bp-kb-load runs): the cached handle must be reopened."""
    c = vectordb.client()
    old = vectordb.collection()
    got = old.get(include=["documents", "metadatas"])
    c.delete_collection(vectordb.COLLECTION)
    new = c.get_or_create_collection(vectordb.COLLECTION, embedding_function=vectordb.embedder(),
                                     metadata={"hnsw:space": "cosine", **old.metadata})
    new.upsert(ids=got["ids"], documents=got["documents"], metadatas=got["metadatas"])
    r = TestClient(app.app).post("/answer", json={"question": "How can I help my cat drink more water?"})
    assert r.status_code == 200 and r.json()["sufficient"]
