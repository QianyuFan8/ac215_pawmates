"""The whole training run (train.main) on the real labelled data, made fast and offline.

What is replaced: MiniLM by a small deterministic hash embedding, the 12x8 sweep by 2x2, latency timing by a
fixed dict, and the output folder by a temp folder (the committed model in trained/ is never touched). What is
real: reading the splits, the rule baseline from rag-service, fitting, the sweep, the acceptance criterion,
and the files the run writes. The real-embedding numbers are in RESULTS.md and checked by
test_the_committed_result_matches_the_committed_model.
"""
import hashlib
import json
import re
import sys

import numpy as np
import pytest

import train
from scope_model import ScopeModel

DIM = 64


def _hash_embed(texts, cache_tag=None, cache_dir=None):
    X = np.zeros((len(texts), DIM), dtype="float32")
    for i, t in enumerate(texts):
        for w in re.findall(r"[a-z]+", t.lower()):
            X[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
    X /= np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)
    return X


@pytest.fixture
def fast_run(tmp_path, monkeypatch):
    monkeypatch.setattr(train, "ART", tmp_path / "out")
    monkeypatch.setattr(train, "embed", _hash_embed)
    monkeypatch.setattr(train, "latency_ms", lambda model, qs: {
        "embed_p50_ms": 1.0, "embed_p95_ms": 1.0, "classify_p50_ms": 0.1, "classify_p95_ms": 0.1,
        "total_p50_ms": 1.1, "total_p95_ms": 1.1, "n": 1})
    monkeypatch.setattr(train, "DEFAULT_GRID", [{"C": 1.0, "class_weight": None}, {"C": 4.0, "class_weight": "balanced"}])
    monkeypatch.setattr(train, "DEFAULT_TAUS", [0.5, 0.9])

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["train.py", "--no-wandb", *args])
        assert train.main() == 0
        return (ScopeModel.load(tmp_path / "out" / "scope_model.json"),
                json.loads((tmp_path / "out" / "results.json").read_text()))
    return run


def test_a_training_run_writes_a_loadable_model_and_its_results(fast_run):
    model, results = fast_run()
    assert model.classes == sorted(train.CATEGORIES) and model.coef.shape == (5, DIM)
    # the model carries what it needs to be interpreted later
    assert model.meta["dataset_version"] == train.dataset_version()
    assert model.meta["strategy"] in ("model", "hybrid")
    assert model.meta["acceptance"].endswith(f"<= {train.MAX_FALSE_REFUSAL}")
    sel = results["selected"]
    assert sel["configurations_tried"] == 2 * 2 * 2       # 2 settings x 2 taus x 2 strategies
    assert {"rules", "model", "hybrid"} == set(results["val"])
    assert len(results["sweep"]) == 4
    # held-out sets are not touched without --final
    assert "challenge" not in results and "gold" not in results


def test_final_also_scores_the_held_out_sets(fast_run, capsys):
    _, results = fast_run("--final")
    for name in ("challenge", "gold"):
        assert {"rules", "model", "hybrid", "selected_strategy"} == set(results[name])
        assert 0 <= results[name]["hybrid"]["restricted_recall"] <= 1
    assert "do not tune after seeing them" in capsys.readouterr().out


def test_the_rules_never_refuse_less_than_the_hybrid(fast_run):
    """The hybrid adds refusals to the rules and never removes one, whatever the classifier learned."""
    _, results = fast_run()
    v = results["val"]
    assert v["hybrid"]["restricted_recall"] >= v["rules"]["restricted_recall"]


class _FakeMiniLM:
    calls = 0

    def __call__(self, texts):
        _FakeMiniLM.calls += 1
        return [[float(len(t)), 1.0, 0.0] for t in texts]


def test_embeddings_are_cached_per_input(tmp_path, monkeypatch, capsys):
    import chromadb.utils.embedding_functions as ef
    monkeypatch.setattr(ef, "DefaultEmbeddingFunction", _FakeMiniLM)
    _FakeMiniLM.calls = 0
    texts = [f"question {i}" for i in range(train.EMBED_BATCH + 3)]
    X = train.embed(texts, "unit", cache_dir=tmp_path)
    assert X.shape == (len(texts), 3) and np.allclose(np.linalg.norm(X, axis=1), 1)
    assert _FakeMiniLM.calls == 2                          # two batches
    assert np.array_equal(train.embed(texts, "unit", cache_dir=tmp_path), X)
    assert _FakeMiniLM.calls == 2                          # same input: read from the cache
    train.embed(texts[:-1], "unit", cache_dir=tmp_path)
    assert _FakeMiniLM.calls == 4                          # different input: embedded again
