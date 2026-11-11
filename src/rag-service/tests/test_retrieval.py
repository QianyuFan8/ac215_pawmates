"""BM25 tokenizer, metadata filter and RRF; no ChromaDB or model files needed."""
import retrieval


def test_rrf_rewards_agreement_between_retrievers():
    fused = retrieval.rrf([["a", "b", "c"], ["c", "a", "d"]], k=60)
    assert max(fused, key=fused.get) == "a"                  # rank 1 + rank 2 beats rank 3 + rank 1
    assert fused["a"] == 1 / 61 + 1 / 62
    assert fused["d"] == 1 / 63 and set(fused) == {"a", "b", "c", "d"}


def test_tokenize_drops_stopwords_and_keeps_clinical_terms():
    assert retrieval.tokenize("What does a high SDMA mean for my cat?") == ["high", "sdma", "mean"]
    assert retrieval.tokenize("IRIS stage 2, a b") == ["iris", "stage", "2"]       # digits kept, single letters dropped


def test_where_filter_subset():
    meta = {"species": "cat", "topic": "ckd"}
    assert retrieval._matches(meta, None)
    assert retrieval._matches(meta, {"species": "cat"})
    assert not retrieval._matches(meta, {"$and": [{"species": "cat"}, {"topic": "dental"}]})


def test_eval_metrics():
    from pipeline.eval_retrieval import metrics
    m = metrics(["x", "ckd", "y", "ckd", "z"], {"ckd", "iris"})
    assert m["hit1"] == 0 and m["hit4"] == 1 and m["recall4"] == 0.5 and m["mrr"] == 0.5


def test_request_during_warmup_waits_for_the_reranker(monkeypatch, tmp_path):
    """Cloud Run bug: warm-up marked the reranker 'tried' before it finished loading, so a request arriving then
    answered without reranking (rerank_ms=0). Now the second caller waits and gets the model."""
    import threading
    import time as _t
    import retrieval
    (tmp_path / "model.onnx").write_bytes(b"")
    monkeypatch.setattr(retrieval, "RERANK_DIR", str(tmp_path))
    monkeypatch.setattr(retrieval, "RERANK_ON", True)
    monkeypatch.setattr(retrieval, "_reranker", {"model": None, "tried": False})

    class Slow:
        def __init__(self, d):
            _t.sleep(0.3)
    monkeypatch.setattr(retrieval, "Reranker", Slow)
    got = []
    first = threading.Thread(target=lambda: got.append(retrieval.reranker()))
    first.start(); _t.sleep(0.05)
    got.append(retrieval.reranker())          # arrives while the first call is still loading
    first.join()
    assert len(got) == 2 and all(isinstance(m, Slow) for m in got) and got[0] is got[1]
