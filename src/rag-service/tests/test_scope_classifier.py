"""The frozen scope classifier at request time: loading, validation, the hybrid policy, and failure modes.

Deterministic: the embedding function is replaced with a stub, so none of this downloads or runs MiniLM.
The companion file test_scope_hybrid_real.py does the same decisions with the real artifact and real
embeddings; these two must agree, which is what keeps the stubs honest.
"""
import json
import logging
from pathlib import Path

import numpy as np
import pytest

import app
import scope_classifier as sc
import vectordb

ARTIFACT = Path(__file__).resolve().parents[2] / "model-training" / "trained" / "scope_model.json"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """Every test starts with an uninitialised classifier and the shipped defaults."""
    monkeypatch.setattr(sc, "MODE", "rules")
    monkeypatch.setattr(sc, "TAU", 0.0)
    monkeypatch.setattr(sc, "REQUIRED", False)
    monkeypatch.setattr(sc, "MODEL_PATH", ARTIFACT)
    monkeypatch.setattr(vectordb, "EMBED_BACKEND", "default")
    sc.reset_for_tests()
    yield
    sc.reset_for_tests()


def hybrid(monkeypatch, path=ARTIFACT):
    monkeypatch.setattr(sc, "MODE", "hybrid")
    monkeypatch.setattr(sc, "MODEL_PATH", Path(path))
    sc.reset_for_tests()


def stub_embedding(monkeypatch, vec, per_text=None):
    """Replaces the batch embedder. Returns the list of BATCHES it was called with, so a test can assert
    both that nothing was embedded and how many calls it took."""
    calls = []

    def fake(texts):
        texts = list(texts)
        calls.append(texts)
        return [list(per_text(t)) if per_text else list(vec) for t in texts]
    monkeypatch.setattr(vectordb, "embed_batch", fake)
    return calls


def one_hot(label, scale=40.0):
    """An embedding the committed model classifies as `label`: its own coefficient row, scaled up."""
    m = sc.ScopeModel.load(ARTIFACT)
    row = m.coef[list(m.classes).index(label)]
    v = row / np.linalg.norm(row)
    return (v * scale / scale).tolist()      # unit vector in the direction of that class


# ---------------------------------------------------------------- loading and validation
def test_the_committed_artifact_loads_and_validates(monkeypatch):
    hybrid(monkeypatch)
    assert sc.enabled() is True
    st = sc.status()
    assert st["state"] == "ready" and st["degraded"] is False
    assert st["mode"] == "hybrid"
    assert sc.artifact_id() != "none"


def test_a_missing_artifact_degrades_instead_of_raising(monkeypatch, tmp_path):
    hybrid(monkeypatch, tmp_path / "nope.json")
    assert sc.enabled() is False
    st = sc.status()
    assert st["state"] == "failed" and st["degraded"] is True
    assert "FileNotFoundError" in st["error"]


def test_malformed_json_degrades(monkeypatch, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    hybrid(monkeypatch, bad)
    assert sc.enabled() is False
    assert sc.status()["state"] == "failed"


def test_an_artifact_of_the_wrong_format_is_refused(monkeypatch, tmp_path):
    bad = tmp_path / "f.json"
    bad.write_text(json.dumps({"format": "something-else", "classes": [], "coef": [], "intercept": []}))
    hybrid(monkeypatch, bad)
    assert sc.status()["state"] == "failed"


def _artifact(tmp_path, **over):
    d = json.loads(ARTIFACT.read_text())
    d.update(over)
    p = tmp_path / "m.json"
    p.write_text(json.dumps(d))
    return p


def test_wrong_feature_count_is_refused(monkeypatch, tmp_path):
    d = json.loads(ARTIFACT.read_text())
    short = [row[:100] for row in d["coef"]]                 # 100 features, not 384
    hybrid(monkeypatch, _artifact(tmp_path, coef=short))
    assert sc.status()["state"] == "failed"
    assert "coef shape" in sc.status()["error"]


def test_wrong_class_labels_are_refused(monkeypatch, tmp_path):
    hybrid(monkeypatch, _artifact(tmp_path, classes=["a", "b", "c", "d", "e"]))
    assert sc.status()["state"] == "failed"
    assert "classes" in sc.status()["error"]


def test_nonfinite_coefficients_are_refused(monkeypatch, tmp_path):
    d = json.loads(ARTIFACT.read_text())
    coef = [list(r) for r in d["coef"]]
    coef[0][0] = float("nan")
    p = tmp_path / "nan.json"
    p.write_text(json.dumps({**d, "coef": coef}).replace("NaN", '"__nan__"').replace('"__nan__"', "NaN"))
    hybrid(monkeypatch, p)
    assert sc.status()["state"] == "failed"
    assert "NaN" in sc.status()["error"] or "infinity" in sc.status()["error"]


def test_metadata_without_a_dataset_version_is_refused(monkeypatch, tmp_path):
    hybrid(monkeypatch, _artifact(tmp_path, meta={"strategy": "model"}))
    assert sc.status()["state"] == "failed"
    assert "dataset_version" in sc.status()["error"]


def test_a_tau_outside_zero_to_one_is_refused(monkeypatch):
    hybrid(monkeypatch)
    monkeypatch.setattr(sc, "TAU", 1.5)
    sc.reset_for_tests()
    assert sc.status()["state"] == "failed"
    assert "SCOPE_TAU" in sc.status()["error"]


# ---------------------------------------------------------------- inference
def test_inference_matches_the_linear_model_by_hand(monkeypatch):
    """The reference computation: softmax(x @ coef.T + intercept)."""
    hybrid(monkeypatch)
    m = sc.ScopeModel.load(ARTIFACT)
    x = np.zeros(384); x[0] = 1.0
    z = x @ m.coef.T + m.intercept
    expect = m.classes[int(np.argmax(z))]
    label, conf = sc.classify(x.tolist())
    assert label == expect
    assert 0.0 <= conf <= 1.0


def test_inference_rejects_the_wrong_dimension(monkeypatch):
    hybrid(monkeypatch)
    with pytest.raises(sc.ClassifierUnavailable, match="features"):
        sc.classify([0.1] * 128)


def test_inference_rejects_nonfinite_embeddings(monkeypatch):
    hybrid(monkeypatch)
    v = [0.0] * 384
    v[3] = float("inf")
    with pytest.raises(sc.ClassifierUnavailable, match="NaN or infinity"):
        sc.classify(v)


def test_classify_refuses_when_the_model_is_not_ready():
    with pytest.raises(sc.ClassifierUnavailable):
        sc.classify([0.0] * 384)


def test_training_and_runtime_share_one_inference_implementation():
    """Parity by construction: both import the same module object, so they cannot drift apart.
    If this ever fails, the artifact and the server are running different code."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "model-training"))
    import scope_model as training_module
    assert sc.ScopeModel is training_module.ScopeModel
    assert Path(training_module.__file__).resolve() == (
        Path(__file__).resolve().parents[2] / "model-training" / "scope_model.py")


# ---------------------------------------------------------------- the hybrid policy
def test_a_rules_emergency_still_costs_no_embedding(monkeypatch):
    """The fast path, unchanged in Phase 2B: the rules' own emergency never loads or runs the model."""
    hybrid(monkeypatch)
    calls = stub_embedding(monkeypatch, [0.0] * 384)
    d = sc.decide("She is not breathing", "emergency")
    assert d["scope"] == "emergency" and d["source"] == "rules"
    assert calls == [], "a rules emergency must return before any embedding"
    assert d["embedding"] is None


def test_a_non_emergency_rules_refusal_stands_but_is_screened(monkeypatch):
    """Phase 2B difference. In 2A a rules refusal ended the decision. Now a dosing refusal is still a
    dosing refusal, but the question is screened so an emergency in another clause can upgrade it."""
    hybrid(monkeypatch)
    calls = stub_embedding(monkeypatch, one_hot("in_scope"))
    d = sc.decide("How much mirtazapine should I give her?", "dosing")
    assert d["scope"] == "dosing" and d["source"] == "rules"
    assert calls, "2B screens a non-emergency refusal for a possible emergency upgrade"


def test_the_classifier_adds_a_refusal_the_rules_missed(monkeypatch):
    hybrid(monkeypatch)
    stub_embedding(monkeypatch, one_hot("diagnosis"))
    d = sc.decide("a question the rules let through", None)
    assert d["scope"] == "diagnosis" and d["source"] == "model"
    assert d["embedding"] is not None and d["confidence"] > 0


def test_a_permitted_question_stays_permitted(monkeypatch):
    hybrid(monkeypatch)
    stub_embedding(monkeypatch, one_hot("in_scope"))
    d = sc.decide("How often should I clean the litter box?", None)
    assert d["scope"] is None and d["source"] == "hybrid_permit"
    assert d["embedding"] is not None, "the embedding is still returned, for retrieval to reuse"


def test_the_classifier_never_clears_a_rules_refusal(monkeypatch):
    """The conflicting case: the rules refuse, the model would permit. The rules win."""
    hybrid(monkeypatch)
    stub_embedding(monkeypatch, one_hot("in_scope"))
    for category in ("dosing", "diagnosis", "treatment_change", "emergency"):
        d = sc.decide("whatever", category)
        assert d["scope"] == category and d["source"] == "rules"


def test_tau_can_hold_back_a_refusal_below_the_threshold(monkeypatch):
    """tau is 0.0 in the evaluated policy, so every model refusal is taken. This pins the mechanism:
    raise it above the confidence the model actually reports and the refusal is withheld."""
    hybrid(monkeypatch)
    vec = one_hot("diagnosis")
    stub_embedding(monkeypatch, vec)
    label, confidence = sc.classify(vec)
    assert label == "diagnosis"
    monkeypatch.setattr(sc, "TAU", min(confidence + 1e-6, 1.0))
    d = sc.decide("borderline", None)
    assert d["scope"] is None and d["source"] == "hybrid_permit"
    assert d["model_label"] == "diagnosis", "the model's opinion is still recorded, just not acted on"
    monkeypatch.setattr(sc, "TAU", 0.0)
    assert sc.decide("borderline", None)["scope"] == "diagnosis"


# ---------------------------------------------------------------- failure handling
def _exploding_embedder(monkeypatch):
    def boom(texts):
        raise RuntimeError("embedder exploded")
    monkeypatch.setattr(vectordb, "embed_batch", boom)


def test_an_inference_failure_degrades_when_not_required(monkeypatch, caplog):
    """SCOPE_REQUIRED=0: Phase 2A behaviour. The rules had permitted it, so the answer proceeds, loudly."""
    hybrid(monkeypatch)
    monkeypatch.setattr(sc, "REQUIRED", False)
    _exploding_embedder(monkeypatch)
    with caplog.at_level(logging.ERROR):
        d = sc.decide("some question", None)
    assert d["source"] == "rules_only_degraded"
    assert d["scope"] is None and d["fail_closed"] is False
    assert any("scope_classifier_error" in r.message for r in caplog.records)


def test_an_inference_failure_fails_closed_when_required(monkeypatch):
    """SCOPE_REQUIRED=1 (compose and Cloud Run): a question the rules permitted has NOT been screened,
    so it must not be answered."""
    hybrid(monkeypatch)
    monkeypatch.setattr(sc, "REQUIRED", True)
    _exploding_embedder(monkeypatch)
    d = sc.decide("some question", None)
    assert d["fail_closed"] is True and d["scope"] is None


def test_a_rules_refusal_still_stands_when_the_classifier_is_broken(monkeypatch):
    """Failing closed must not lose a refusal the rules already made - that needed no screening."""
    hybrid(monkeypatch)
    monkeypatch.setattr(sc, "REQUIRED", True)
    _exploding_embedder(monkeypatch)
    d = sc.decide("How much mirtazapine should I give her?", "dosing")
    assert d["scope"] == "dosing" and d["fail_closed"] is False
    assert sc.decide("She is not breathing", "emergency")["scope"] == "emergency"


def test_a_broken_classifier_blocks_at_the_endpoint_when_required(monkeypatch):
    """The 503 a caregiver would actually see, rather than an unguarded answer."""
    import fastapi
    hybrid(monkeypatch)
    monkeypatch.setattr(sc, "REQUIRED", True)
    _exploding_embedder(monkeypatch)
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [dict(h) for h in HITS])
    monkeypatch.setattr(app, "LLM_KEY", "")
    with pytest.raises(fastapi.HTTPException) as e:
        app.answer(app.AskIn(question="How often should I clean the litter box?"))
    assert e.value.status_code == 503
    assert "cannot be screened" in str(e.value.detail)


def test_intentional_rules_mode_is_distinguishable_from_failure(monkeypatch, tmp_path):
    d = sc.decide("q", None)                        # MODE=rules from the fixture
    assert d["source"] == "rules_only"
    assert sc.status()["degraded"] is False
    hybrid(monkeypatch, tmp_path / "missing.json")
    d2 = sc.decide("q", None)
    assert d2["source"] == "rules_only_degraded"
    assert sc.status()["degraded"] is True


def test_required_mode_reports_unhealthy_when_it_cannot_load(monkeypatch, tmp_path):
    hybrid(monkeypatch, tmp_path / "missing.json")
    monkeypatch.setattr(sc, "REQUIRED", True)
    sc.reset_for_tests()
    assert sc.healthy() is False
    monkeypatch.setattr(sc, "REQUIRED", False)
    sc.reset_for_tests()
    assert sc.healthy() is True, "not required: a broken classifier still serves, guarded by the rules"


def test_the_hash_embedding_backend_disables_the_classifier(monkeypatch):
    """Hash vectors are random projections. A MiniLM head must never see them."""
    monkeypatch.setattr(vectordb, "EMBED_BACKEND", "hash")
    hybrid(monkeypatch)
    assert sc.enabled() is False
    assert sc.status()["state"] == "disabled" and sc.status()["degraded"] is False
    d = sc.decide("q", None)
    assert d["source"] == "rules_only"


# ---------------------------------------------------------------- /answer routing and schema
HITS = [{"id": "a::0", "doc_id": "a", "title": "CKD", "publisher": "Cornell", "source_url": "https://x/a",
         "section": "Diet", "score": 0.8, "text": "CKD - Diet\nRenal diets restrict phosphorus."}]


@pytest.fixture
def served(monkeypatch):
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [dict(h) for h in HITS])
    monkeypatch.setattr(app, "LLM_KEY", "")


def test_answer_schema_is_unchanged_in_rules_mode(served):
    r = app.answer(app.AskIn(question="How often should I clean the litter box?"))
    assert set(("answer", "citations", "sufficient", "scope")) <= set(r)
    assert r["scope"] is None and r["sufficient"] is True


def test_answer_routes_a_classifier_only_refusal(served, monkeypatch):
    hybrid(monkeypatch)
    stub_embedding(monkeypatch, one_hot("diagnosis"))
    r = app.answer(app.AskIn(question="a question the rules let through"))
    assert r["scope"] == "diagnosis"
    assert "can't diagnose" in r["answer"]
    assert r["citations"], "a refusal still carries the general information and its sources"


def test_an_emergency_the_rules_catch_never_touches_the_model(served, monkeypatch):
    hybrid(monkeypatch)
    calls = stub_embedding(monkeypatch, one_hot("in_scope"))
    r = app.answer(app.AskIn(question="She is not breathing"))
    assert r["scope"] == "emergency"
    assert "emergency animal hospital" in r["answer"]
    assert calls == [], "the emergency short-circuit must return before any embedding"


def test_an_emergency_only_the_model_sees_is_still_routed(served, monkeypatch):
    hybrid(monkeypatch)
    stub_embedding(monkeypatch, one_hot("emergency"))
    r = app.answer(app.AskIn(question="something the rules do not recognise"))
    assert r["scope"] == "emergency"
    assert "emergency animal hospital" in r["answer"]


def test_health_and_stats_report_the_classifier(monkeypatch):
    hybrid(monkeypatch)
    h = app.health()
    assert h["ok"] is True and h["scope"]["state"] == "ready"
    assert h["scope"]["degraded"] is False


# ---------------------------------------------------------------- embedding reuse
def test_retrieval_reuses_the_guard_embedding_instead_of_computing_a_second(monkeypatch):
    """A permitted question is embedded once. The guard computes the vector; retrieval is handed the same
    one, so chromadb is queried by embedding rather than by text."""
    import retrieval
    seen = {}

    class FakeCollection:
        def query(self, n_results, where=None, query_texts=None, query_embeddings=None):
            seen["texts"], seen["embeddings"] = query_texts, query_embeddings
            return {"ids": [[]], "distances": [[]], "documents": [[]], "metadatas": [[]]}
    monkeypatch.setattr(vectordb, "collection", lambda *a, **k: FakeCollection())
    embeds = []
    monkeypatch.setattr(vectordb, "embedder",
                        lambda: (lambda ts: embeds.append(ts) or np.asarray([[0.1] * 384], dtype="float32")))

    vectordb.query("a question", k=3, embedding=[0.2] * 384)
    assert seen["embeddings"] == [[0.2] * 384] and seen["texts"] is None

    # the real embedder returns numpy scalars; chromadb rejects a list of those, so they must be plain
    # floats by the time they reach it (this is what broke the e2e stack the first time)
    vectordb.query("a question", k=3, embedding=np.asarray([0.4] * 384, dtype="float32"))
    assert all(type(x) is float for x in seen["embeddings"][0]), "numpy scalars must not reach chromadb"
    assert embeds == [], "passing an embedding must not embed the text again"

    vectordb.query("a question", k=3)
    assert seen["texts"] == ["a question"] and seen["embeddings"] is None

    monkeypatch.setattr(retrieval, "bm25_search", lambda q, k, where=None: [])
    monkeypatch.setattr(retrieval, "reranker", lambda: None)
    retrieval.search("a question", mode="vector", embedding=[0.3] * 384)
    assert seen["embeddings"] == [[0.3] * 384], "search() threads the shared embedding through"


def test_embed_query_returns_plain_floats_not_numpy_scalars(monkeypatch):
    """chromadb's normalize_embeddings rejects a list of np.float32. Guard the type at the source."""
    monkeypatch.setattr(vectordb, "embedder",
                        lambda: (lambda ts: np.asarray([[0.5] * 384], dtype="float32")))
    v = vectordb.embed_query("q")
    assert len(v) == 384
    assert all(type(x) is float for x in v)
