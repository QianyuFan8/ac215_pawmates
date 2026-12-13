"""kb-preprocess and kb-embed-load end to end, against an embedded ChromaDB in a temp folder.

EMBED_BACKEND=hash replaces the MiniLM download with a deterministic bag-of-words embedding, so this runs
offline; the real model is exercised by the compose stack and the rag-service retrieval tests.
"""
import json
from pathlib import Path

import pytest

import vectordb
from pipeline import chunk, common, embed_load

KB_DOCS = Path(__file__).resolve().parents[3] / "knowledge_base" / "docs"


@pytest.fixture
def artifacts(tmp_path, monkeypatch):
    for mod in (common, chunk, embed_load):        # common: where the step logs go
        monkeypatch.setattr(mod, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(chunk, "KB_DIR", str(KB_DOCS))
    return tmp_path


@pytest.fixture
def embedded_chroma(tmp_path, monkeypatch):
    """An embedded (on-disk) ChromaDB and the offline hash embedding; module caches reset around the test."""
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    monkeypatch.setattr(vectordb, "EMBED_BACKEND", "hash")
    monkeypatch.setattr(vectordb, "EMBED_MODEL_NAME", "hash-bow-384 (TEST ONLY)")   # set at import from the env
    for name in ("_client", "_coll", "_coll_owner", "_embedder"):
        monkeypatch.setattr(vectordb, name, None)
    yield
    for name in ("_client", "_coll", "_coll_owner", "_embedder"):
        setattr(vectordb, name, None)


def test_common_helpers(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "ARTIFACTS", tmp_path)
    log = common.logger("unit-step")
    log.info("hello")
    assert "hello" in (tmp_path / "logs" / "unit-step.log").read_text()
    p = common.write_json(tmp_path / "a" / "b.json", {"x": "é"})
    assert json.loads(p.read_text()) == {"x": "é"}
    assert common.now().endswith("+00:00")


def test_preprocess_writes_chunks_and_manifest(artifacts):
    chunk.main()
    chunks = [json.loads(line) for line in open(artifacts / "kb" / "chunks.jsonl")]
    manifest = json.loads((artifacts / "kb" / "manifest.json").read_text())
    assert manifest["chunks"] == len(chunks) > 0
    assert manifest["docs"] == len(list(KB_DOCS.glob("*.md")))
    assert {c["metadata"]["kb_snapshot"] for c in chunks} == {manifest["snapshot_id"]}
    assert manifest["chunk_chars"]["min"] <= manifest["chunk_chars"]["median"] <= manifest["chunk_chars"]["max"]


def test_preprocess_accepts_the_matching_collector_snapshot(artifacts):
    chunk.main()
    snap = json.loads((artifacts / "kb" / "manifest.json").read_text())["snapshot_id"]
    (artifacts / "raw").mkdir()
    (artifacts / "raw" / "manifest.json").write_text(json.dumps({"snapshot_id": snap}))
    chunk.main()                                            # the same input as the collector published: fine


def test_preprocess_refuses_input_that_is_not_the_collected_snapshot(artifacts):
    (artifacts / "raw").mkdir()
    (artifacts / "raw" / "manifest.json").write_text(json.dumps({"snapshot_id": "kb-000000000000"}))
    with pytest.raises(SystemExit, match="data-collector snapshot kb-000000000000"):
        chunk.main()


def test_embed_load_fills_the_collection_and_records_it(artifacts, embedded_chroma):
    chunk.main()
    embed_load.main()
    info = json.loads((artifacts / "kb" / "vectordb.json").read_text())
    n = sum(1 for _ in open(artifacts / "kb" / "chunks.jsonl"))
    assert info["count"] == n and info["embed_model"].startswith("hash")
    coll = vectordb.collection()
    assert coll.count() == n and coll.metadata["kb_snapshot"] == info["kb_snapshot"]
    hits = vectordb.query("How much water should my cat drink?", k=3)
    assert len(hits) == 3 and all({"id", "score", "text", "doc_id"} <= h.keys() for h in hits)


def test_embed_load_resets_the_collection_each_run(artifacts, embedded_chroma):
    chunk.main()
    coll = vectordb.collection(reset=True)
    vectordb.upsert_chunks(coll, [{"id": "stale::000", "document": "old text", "metadata": {"doc_id": "stale"}}])
    embed_load.main()
    assert vectordb.collection().get(ids=["stale::000"])["ids"] == []   # the DB equals exactly one snapshot


def test_upsert_batches_and_hash_embedding_is_normalised(embedded_chroma):
    coll = vectordb.collection(reset=True)
    docs = [{"id": f"d::{i:03d}", "document": f"cats drink water {i}", "metadata": {"doc_id": "d"}} for i in range(5)]
    assert vectordb.upsert_chunks(coll, docs, batch=2) == 5
    v = vectordb.HashEmbedding()(["Water water cat"])[0]
    assert len(v) == 384 and abs(sum(x * x for x in v) - 1) < 1e-9
    assert vectordb.HashEmbedding()([""])[0] == [0.0] * 384      # no words: a zero vector, not a division error
    assert vectordb.HashEmbedding().name() == "hash"


def test_local_chroma_needs_no_id_token():
    assert vectordb._id_token_headers("http://chromadb:8000") == {}


def test_client_gives_up_with_a_clear_error_when_chroma_never_starts(monkeypatch):
    monkeypatch.delenv("CHROMA_PATH", raising=False)
    monkeypatch.setattr(vectordb, "_client", None)
    monkeypatch.setattr(vectordb.time, "sleep", lambda s: None)
    calls = []

    def down(**kw):
        calls.append(kw)
        raise ConnectionError("refused")
    monkeypatch.setattr(vectordb.chromadb, "HttpClient", down)
    with pytest.raises(RuntimeError, match="chromadb not reachable"):
        vectordb.client(retries=3)
    assert len(calls) == 3 and calls[0]["port"] == 8000 and calls[0]["ssl"] is False
