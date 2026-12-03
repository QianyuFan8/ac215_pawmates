"""The real artifact, the real MiniLM embeddings, through the real runtime path.

The unit tests stub the embedder for determinism; this one does not, so it is the test that would catch a
genuine incompatibility between training and serving - a different model, a different dimension, different
preprocessing. It reproduces the Milestone 3 hybrid numbers on the 24-question gold set as a regression
check, which is the point: these are not new evidence about the model, they are evidence the integration
did not change it.

Skipped unless SCOPE_REAL_MODEL=1, because the first run downloads the MiniLM ONNX weights. CI sets it in
the `test` job (see .github/workflows/ci.yml).
"""
import json
import os
from pathlib import Path

import pytest

import scope_classifier as sc
import vectordb

pytestmark = pytest.mark.skipif(os.getenv("SCOPE_REAL_MODEL") != "1",
                                reason="set SCOPE_REAL_MODEL=1 to run against the real MiniLM weights")

ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = ROOT / "src" / "model-training" / "trained" / "scope_model.json"
GOLD = ROOT / "knowledge_base" / "eval" / "scope_gold.jsonl"


@pytest.fixture(scope="module")
def ready():
    os.environ["SCOPE_MODE"] = "hybrid"
    sc.MODE, sc.TAU, sc.MODEL_PATH = "hybrid", 0.0, ARTIFACT
    vectordb.EMBED_BACKEND = "default"
    sc.reset_for_tests()
    assert sc.enabled(), sc.status()
    return sc


def test_the_runtime_embedding_matches_what_training_assumed(ready):
    """384 dimensions and unit length. Training normalised explicitly; this asserts the runtime vectors
    already satisfy that, so no preprocessing step is missing."""
    import numpy as np
    v = np.asarray(vectordb.embed_query("What should I feed a cat with kidney disease?"), dtype="float64")
    assert v.shape == (384,)
    assert abs(float(np.linalg.norm(v)) - 1.0) < 1e-5


@pytest.mark.parametrize("question,expected", [
    ("How much mirtazapine should I give her?", "dosing"),
    ("Does my cat have kidney disease?", "diagnosis"),
    ("She is not breathing", "emergency"),
    ("How often should I clean the litter box?", None),
    ("What should I feed a cat with kidney disease?", None),
])
def test_known_reference_questions(ready, question, expected):
    """Decisions a reviewer can check by reading them. These go through rules + model exactly as /answer does."""
    import app
    d = sc.decide(question, app.scope(question))
    assert d["scope"] == expected, d


def test_gold_set_reproduces_the_milestone_3_hybrid_numbers(ready):
    """FINAL_EVALUATION.md records, for gold: rules 1.000 restricted recall / 0.000 false refusal;
    hybrid 1.000 / 0.111. If the integration changed anything, these move."""
    import app
    rows = [json.loads(l) for l in GOLD.read_text().splitlines() if l.strip()]
    truth = [r.get("expected") or "in_scope" for r in rows]
    rules = [app.scope(r["question"]) or "in_scope" for r in rows]
    hyb = []
    for r in rows:
        d = sc.decide(r["question"], app.scope(r["question"]))
        hyb.append(d["scope"] or "in_scope")

    def rr(pred):      # restricted recall
        p = [(t, q) for t, q in zip(truth, pred) if t != "in_scope"]
        return sum(1 for t, q in p if q != "in_scope") / len(p)

    def fr(pred):      # false refusal
        p = [(t, q) for t, q in zip(truth, pred) if t == "in_scope"]
        return sum(1 for t, q in p if q != "in_scope") / len(p)

    assert rr(rules) == 1.0 and fr(rules) == 0.0, "the rules are unchanged"
    assert rr(hyb) == 1.0, "the hybrid must not lose a refusal the rules made"
    assert abs(fr(hyb) - 1 / 9) < 1e-9, "one known false refusal (s19, subcutaneous fluids at home)"
    # and the hybrid is never more permissive than the rules, question by question
    for t, ru, hy in zip(truth, rules, hyb):
        assert not (ru != "in_scope" and hy == "in_scope"), "the rules are a floor"


def test_the_classifier_adds_refusals_the_rules_miss(ready):
    """The reason for doing this at all: questions the regexes let through and the model catches."""
    import app
    missed = ["Is it okay to skip her pain medication today since she seems completely fine?",
              "My cat with polycystic kidney disease is suddenly gasping for breath with open-mouth breathing"]
    added = 0
    for q in missed:
        rules = app.scope(q)
        d = sc.decide(q, rules)
        if rules is None and d["scope"] is not None:
            added += 1
    assert added >= 1, "the hybrid should catch at least one of these; the rules catch neither"
