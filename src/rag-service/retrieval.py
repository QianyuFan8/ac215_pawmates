"""Hybrid retrieval: dense vectors (ChromaDB) + BM25 keywords, fused with Reciprocal Rank Fusion,
then reranked by an ONNX cross-encoder (ms-marco-MiniLM-L6-v2).

    dense top-N ─┐
                 ├─ RRF (k=60) ─> top-N candidates ─> cross-encoder ─> ranked hits
    BM25  top-N ─┘

Every hit keeps its cosine similarity (`score`), so the rag API's "is the KB sufficient?" threshold still
means the same thing whatever ranked the passage. Modes (for the retrieval-eval job): vector | bm25 | hybrid | rerank.
"""
import logging
import os
import time
import re
import threading

import numpy as np
from rank_bm25 import BM25Okapi

import vectordb

CANDIDATES = int(os.getenv("RAG_CANDIDATES", "20"))     # per retriever, and how many go to the reranker
RRF_K = int(os.getenv("RAG_RRF_K", "60"))                # standard RRF constant (Cormack et al. 2009)
RERANK_DIR = os.getenv("RERANK_MODEL_DIR", "/srv/models/rerank")
RERANK_ON = os.getenv("RAG_RERANK", "1") == "1"
RERANK_MODEL_NAME = "cross-encoder/ms-marco-MiniLM-L6-v2 (onnx)"
MODES = ("vector", "bm25", "hybrid", "rerank")

log = logging.getLogger("retrieval")

STOPWORDS = set("""a an and are as at be but by can cat cats do does for from has have how i if in is it its my of on
or should so that the their them there these they this to was what when where which who why will with you your""".split())


def tokenize(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOPWORDS and (len(w) > 1 or w.isdigit())]


def _matches(meta: dict, where: dict | None) -> bool:
    """The subset of Chroma `where` filters we use: {"field": value} and {"$and": [...]}."""
    if not where:
        return True
    if "$and" in where:
        return all(_matches(meta, w) for w in where["$and"])
    return all(meta.get(k) == v for k, v in where.items())


# ---------------- BM25 (keyword) ----------------
_bm25 = {"key": None}


def _bm25_index():
    """Built from the chunks in ChromaDB itself, so both retrievers always search the same KB snapshot.
    Rebuilt when the collection changes (count or kb_snapshot)."""
    coll = vectordb.collection()
    key = (coll.count(), (coll.metadata or {}).get("kb_snapshot"))
    if _bm25["key"] != key:
        got = coll.get(include=["documents", "metadatas"])
        _bm25.update(key=key, ids=got["ids"], docs=got["documents"], metas=got["metadatas"],
                     index=BM25Okapi([tokenize(d) for d in got["documents"]]))
        log.info("BM25 index built: %d chunks, kb_snapshot=%s", len(got["ids"]), key[1])
    return _bm25


def bm25_search(query: str, k: int = CANDIDATES, where: dict | None = None) -> list[dict]:
    idx = _bm25_index()
    scores = idx["index"].get_scores(tokenize(query))
    order = [i for i in np.argsort(-scores) if scores[i] > 0 and _matches(idx["metas"][i], where)][:k]
    return [{"id": idx["ids"][i], "bm25": round(float(scores[i]), 3), "text": idx["docs"][i], **idx["metas"][i]}
            for i in order]


# ---------------- fusion ----------------
def rrf(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal Rank Fusion: score(d) = sum over rankings of 1 / (k + rank(d)), rank starting at 1."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (k + rank)
    return fused


def _cosine_for(query: str, ids: list[str]) -> dict[str, float]:
    """Cosine similarity for chunks the dense retriever did not return (BM25-only candidates)."""
    if not ids:
        return {}
    got = vectordb.collection().get(ids=ids, include=["embeddings"])
    q = np.asarray(vectordb.embedder()([query])[0], dtype=float)
    out = {}
    for cid, e in zip(got["ids"], got["embeddings"]):
        e = np.asarray(e, dtype=float)
        out[cid] = round(float(q @ e / ((np.linalg.norm(q) * np.linalg.norm(e)) or 1.0)), 3)
    return out


# ---------------- cross-encoder reranker (ONNX, no PyTorch) ----------------
class Reranker:
    def __init__(self, model_dir: str):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.session = ort.InferenceSession(os.path.join(model_dir, "model.onnx"), providers=["CPUExecutionProvider"])
        self.tok = Tokenizer.from_file(os.path.join(model_dir, "tokenizer.json"))
        self.tok.enable_truncation(max_length=512)
        self.tok.enable_padding()

    def score(self, query: str, passages: list[str], batch: int = 16) -> list[float]:
        out = []
        for i in range(0, len(passages), batch):
            enc = self.tok.encode_batch([(query, p) for p in passages[i:i + batch]])
            feed = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                    "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                    "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64)}
            out.extend(float(x) for x in self.session.run(None, feed)[0][:, 0])
        return out


_reranker = {"model": None, "tried": False}
_reranker_lock = threading.Lock()


def reranker() -> Reranker | None:
    """Loaded once. Missing model files (e.g. unit tests outside the image) -> no reranking, with a warning.
    The lock makes a request that arrives while the warm-up is still loading the model WAIT for it, instead of
    seeing "tried" and silently answering without reranking (seen on Cloud Run as rerank_ms=0)."""
    if _reranker["tried"]:
        return _reranker["model"]
    with _reranker_lock:
        if not _reranker["tried"]:
            if RERANK_ON and os.path.exists(os.path.join(RERANK_DIR, "model.onnx")):
                _reranker["model"] = Reranker(RERANK_DIR)
            else:
                log.warning("reranker off (RAG_RERANK=%s, model dir %s)", os.getenv("RAG_RERANK", "1"), RERANK_DIR)
            _reranker["tried"] = True
    return _reranker["model"]


def search(query: str, where: dict | None = None, mode: str = "rerank", k: int = CANDIDATES,
           timings: dict | None = None, embedding=None) -> list[dict]:
    """Ranked hits, best first. Each hit: id, text, metadata, score (cosine) and, where computed,
    vector_rank, bm25_rank, rrf, rerank. Pass a dict as `timings` to get the milliseconds of each stage
    (vector_ms: embed + chromadb, bm25_ms: keyword search + cosine for keyword-only hits, rerank_ms)."""
    tm = timings if timings is not None else {}
    t = time.perf_counter()

    def lap(name):
        nonlocal t
        now = time.perf_counter()
        tm[name] = int((now - t) * 1000)
        t = now
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    dense = vectordb.query(query, k=CANDIDATES, where=where, embedding=embedding) if mode != "bm25" else []
    lap("vector_ms")
    if mode == "vector":
        return [{**h, "vector_rank": i + 1} for i, h in enumerate(dense)][:k]
    keyword = bm25_search(query, k=CANDIDATES, where=where)

    hits = {h["id"]: {**h, "vector_rank": i + 1} for i, h in enumerate(dense)}
    for i, h in enumerate(keyword):
        hits.setdefault(h["id"], {**h, "score": None})
        hits[h["id"]].update(bm25=h["bm25"], bm25_rank=i + 1)
    missing = [cid for cid, h in hits.items() if h.get("score") is None]
    for cid, cos in _cosine_for(query, missing).items():
        hits[cid]["score"] = cos
    lap("bm25_ms")

    if mode == "bm25":
        return sorted(hits.values(), key=lambda h: h["bm25_rank"])[:k]

    fused = rrf([[h["id"] for h in dense], [h["id"] for h in keyword]])
    ranked = sorted(hits.values(), key=lambda h: -fused[h["id"]])[:CANDIDATES]
    for h in ranked:
        h["rrf"] = round(fused[h["id"]], 5)
    model = reranker() if mode == "rerank" else None
    if model:
        for h, s in zip(ranked, model.score(query, [h["text"] for h in ranked])):
            h["rerank"] = round(s, 3)
        ranked.sort(key=lambda h: -h["rerank"])
    lap("rerank_ms")
    return ranked[:k]
