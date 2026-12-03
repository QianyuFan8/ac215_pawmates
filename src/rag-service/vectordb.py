"""ChromaDB access shared by the rag API and the pipeline steps (embed_load, retrieve_demo)."""
import hashlib
import os
import re
import time
from urllib.parse import urlparse

import chromadb

CHROMA_URL = os.getenv("CHROMA_URL", "http://localhost:8000")   # local: http://chromadb:8000 ; Cloud Run: https://<chromadb url>
COLLECTION = os.getenv("RAG_COLLECTION", "care_kb")
EMBED_BACKEND = os.getenv("EMBED_BACKEND", "default")            # default = all-MiniLM-L6-v2 (ONNX); hash = offline tests only
EMBED_MODEL_NAME = "all-MiniLM-L6-v2 (onnx, chromadb DefaultEmbeddingFunction)" if EMBED_BACKEND == "default" \
    else "hash-bow-384 (TEST ONLY)"

_client = _coll = _coll_owner = None
_client_born = 0.0


def _id_token_headers(url: str) -> dict:
    """Cloud Run -> private chromadb service needs a Google ID token (audience = its URL)."""
    if not url.startswith("https://"):
        return {}
    import google.auth.transport.requests
    import google.oauth2.id_token
    tok = google.oauth2.id_token.fetch_id_token(google.auth.transport.requests.Request(), url.rstrip("/"))
    return {"Authorization": f"Bearer {tok}"}


class HashEmbedding:
    """Deterministic bag-of-words hashing; ONLY for offline smoke tests without the MiniLM download."""
    def __call__(self, input):
        out = []
        for t in input:
            v = [0.0] * 384
            for w in re.findall(r"[a-z]+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 384] += 1.0
            n = sum(x * x for x in v) ** 0.5 or 1.0
            out.append([x / n for x in v])
        return out

    def name(self):
        return "hash"


_embedder = None


def embedder():
    """One instance per process: each new DefaultEmbeddingFunction reloads the ONNX model (~300 ms)."""
    global _embedder
    if _embedder is None:
        if EMBED_BACKEND == "hash":
            _embedder = HashEmbedding()
        else:
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            _embedder = DefaultEmbeddingFunction()
    return _embedder


def client(retries: int = 30):
    """HTTP client to the chromadb container (waits for it to come up)."""
    global _client, _client_born
    if _client is None or time.time() - _client_born > 45 * 60:   # rebuild before an ID token expires
        if os.getenv("CHROMA_PATH"):   # embedded mode: tests and the Vertex RAG pipeline (src/workflow/rag_pipeline.py)
            _client = chromadb.PersistentClient(path=os.getenv("CHROMA_PATH"))
        else:
            u = urlparse(CHROMA_URL)
            last = None
            for _ in range(retries):
                try:
                    _client = chromadb.HttpClient(host=u.hostname, port=u.port or (443 if u.scheme == "https" else 8000),
                                                  ssl=u.scheme == "https", headers=_id_token_headers(CHROMA_URL))
                    _client.heartbeat()
                    break
                except Exception as e:   # chromadb still starting
                    last = e
                    time.sleep(2)
            else:
                raise RuntimeError(f"chromadb not reachable at {CHROMA_URL}: {last}")
        _client_born = time.time()
    return _client


def collection(reset: bool = False, metadata: dict | None = None, refresh: bool = False):
    """The collection handle, cached. refresh=True looks it up again: the kb-load job deletes and recreates the
    collection, and a handle to the old one then fails with InvalidCollectionException until it is reopened."""
    global _coll, _coll_owner
    c = client()
    if refresh:
        _coll = None
    if reset:
        try:
            c.delete_collection(COLLECTION)
        except Exception:
            pass
        _coll = None
    if _coll is None or reset or _coll_owner is not c:
        md = {"hnsw:space": "cosine", **(metadata or {})}
        _coll = c.get_or_create_collection(COLLECTION, embedding_function=embedder(), metadata=md)
        _coll_owner = c
    return _coll


def upsert_chunks(coll, chunks: list[dict], batch: int = 64) -> int:
    for i in range(0, len(chunks), batch):
        b = chunks[i:i + batch]
        coll.upsert(ids=[x["id"] for x in b], documents=[x["document"] for x in b], metadatas=[x["metadata"] for x in b])
    return coll.count()


def embed_query(text: str) -> list[float]:
    """The query embedding, as the collection's own embedding function produces it. Exposed so the scope
    classifier and retrieval can share one embedding of the same question instead of computing two.

    Plain Python floats, not numpy scalars: chromadb's normalize_embeddings accepts a list of floats, a
    list of lists or a numpy array, but NOT a list of np.float32 scalars, which is what list() over a numpy
    row produces. Returning those raised ValueError inside collection.query().
    """
    return [float(x) for x in embedder()([text])[0]]


def embed_batch(texts: list[str]) -> list[list[float]]:
    """Several texts in ONE call to the embedding function.

    Measured, not assumed: this does NOT make the work cheaper. One batch of 4 took 298 ms against 275 ms
    for 4 separate calls on the same machine - the ONNX runtime here is already saturating the cores on a
    single short text, so cost scales with the number of texts either way. The batch is kept because it is
    one call site, one error path and one timing, not because it is faster.
    """
    return [[float(x) for x in row] for row in embedder()(list(texts))]


def query(text: str, k: int = 5, where: dict | None = None, embedding=None) -> list[dict]:
    """`embedding`: a vector from embed_query() for this same text. Passing it skips re-embedding; the
    result is identical, because it is the vector query_texts would have produced."""
    if embedding is not None:
        r = collection().query(query_embeddings=[[float(x) for x in embedding]], n_results=k, where=where)
    else:
        r = collection().query(query_texts=[text], n_results=k, where=where)
    return [{"id": cid, "score": round(1 - r["distances"][0][i], 3), "text": r["documents"][0][i], **r["metadatas"][0][i]}
            for i, cid in enumerate(r["ids"][0])]
