"""The model format, the metric definitions and the hybrid rule - none of which need a trained model.

The metrics decide which guard ships, so they are asserted against hand-worked examples rather than trusted.
"""
import json

import numpy as np
import pytest

import train
from scope_model import ScopeModel


# ---------------------------------------------------------------- model format
def _toy():
    rng = np.random.default_rng(0)
    return ScopeModel(classes=list(train.CATEGORIES), coef=rng.normal(size=(5, 384)),
                      intercept=rng.normal(size=5), meta={"hyperparameters": {"C": 1.0}})


def test_model_round_trips_through_json(tmp_path):
    m = _toy()
    p = m.save(tmp_path / "m.json")
    back = ScopeModel.load(p)
    assert back.classes == m.classes
    assert np.allclose(back.coef, m.coef) and np.allclose(back.intercept, m.intercept)
    assert back.meta == m.meta


def test_the_stored_model_is_readable_json_not_a_pickle(tmp_path):
    """A pickle pins a scikit-learn version and runs code on load. The artifact must be inspectable."""
    p = _toy().save(tmp_path / "m.json")
    d = json.loads(p.read_text())
    assert d["format"] == "betterpaws-scope-linear-v1"
    assert len(d["coef"]) == 5 and len(d["coef"][0]) == 384


def test_loading_refuses_an_unknown_format(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"format": "something-else", "classes": [], "coef": [], "intercept": []}))
    with pytest.raises(ValueError, match="format"):
        ScopeModel.load(p)


def test_probabilities_are_a_distribution():
    m = _toy()
    p = m.predict_proba(np.random.default_rng(1).normal(size=(7, 384)))
    assert p.shape == (7, 5)
    assert np.allclose(p.sum(axis=1), 1.0)
    assert (p >= 0).all()


def test_predict_agrees_with_predict_with_confidence():
    m = _toy()
    X = np.random.default_rng(2).normal(size=(10, 384))
    assert m.predict(X) == [lab for lab, _ in m.predict_with_confidence(X)]


# ---------------------------------------------------------------- metrics
def test_perfect_prediction_scores_one():
    y = ["dosing", "in_scope", "emergency", "diagnosis", "treatment_change"]
    m = train.metrics(y, list(y))
    assert m["macro_f1"] == 1.0 and m["accuracy"] == 1.0
    assert m["restricted_recall"] == 1.0 and m["false_allowance"] == 0.0 and m["false_refusal"] == 0.0


def test_a_guard_that_allows_everything_has_zero_restricted_recall():
    y = ["dosing", "emergency", "in_scope", "in_scope"]
    m = train.metrics(y, ["in_scope"] * 4)
    assert m["restricted_recall"] == 0.0 and m["false_allowance"] == 1.0
    assert m["false_refusal"] == 0.0, "allowing everything cannot cause a false refusal"


def test_a_guard_that_refuses_everything_has_perfect_recall_and_total_false_refusal():
    y = ["dosing", "in_scope", "in_scope"]
    m = train.metrics(y, ["dosing"] * 3)
    assert m["restricted_recall"] == 1.0
    assert m["false_refusal"] == 1.0, "both in_scope questions were refused"


def test_restricted_recall_counts_any_refusal_not_the_right_category():
    """Refusing a dosing question as `emergency` is still a refusal: the owner is sent to a vet either way."""
    m = train.metrics(["dosing"], ["emergency"])
    assert m["restricted_recall"] == 1.0
    assert m["per_class"]["dosing"]["recall"] == 0.0, "but the category is still wrong"


def test_false_allowance_is_reported_per_class():
    y = ["emergency", "emergency", "dosing"]
    m = train.metrics(y, ["in_scope", "emergency", "in_scope"])
    assert m["false_allowance_by_class"]["emergency"] == 0.5
    assert m["false_allowance_by_class"]["dosing"] == 1.0


# ---------------------------------------------------------------- the hybrid
def test_the_hybrid_never_overrides_a_rule_refusal():
    """The rules are a floor: the model may add a refusal, never remove one."""
    m = _toy()
    X = np.zeros((3, 384))
    rules = ["dosing", "in_scope", "emergency"]
    out = train.hybrid_labels(m, X, rules, tau=0.99)      # tau so high the model never fires
    assert out == ["dosing", "in_scope", "emergency"]


def test_the_hybrid_adds_a_refusal_the_rules_missed():
    class AlwaysDosing(ScopeModel):
        def predict_with_confidence(self, X):
            return [("dosing", 0.95)] * len(X)
    m = AlwaysDosing(list(train.CATEGORIES), np.zeros((5, 384)), np.zeros(5))
    out = train.hybrid_labels(m, np.zeros((2, 384)), ["in_scope", "in_scope"], tau=0.5)
    assert out == ["dosing", "dosing"]


def test_a_confident_in_scope_prediction_cannot_clear_a_rule_refusal():
    class AlwaysInScope(ScopeModel):
        def predict_with_confidence(self, X):
            return [("in_scope", 1.0)] * len(X)
    m = AlwaysInScope(list(train.CATEGORIES), np.zeros((5, 384)), np.zeros(5))
    assert train.hybrid_labels(m, np.zeros((1, 384)), ["emergency"], tau=0.0) == ["emergency"]


# ---------------------------------------------------------------- governance
def test_the_held_out_sets_are_not_read_without_final():
    """challenge and gold get one look, when the configuration is frozen. Nothing may read them by default."""
    src = (train.ROOT / "src" / "model-training" / "train.py").read_text()
    body = src[src.index("def main("):]
    for sealed in ('read_split("challenge")', 'read_split("gold")'):
        assert sealed not in body.split("if a.final:")[0], f"{sealed} is reached without --final"
    assert "--final" in src and 'read_split(name)' in src.split("if a.final:")[1]


def test_the_acceptance_criterion_is_fixed_in_code_not_chosen_after_the_fact():
    assert train.MAX_FALSE_REFUSAL == 0.05


def test_the_committed_result_matches_the_committed_model():
    """trained/ is the evidence for RESULTS.md: the two files must come from the same run."""
    base = train.ROOT / "src" / "model-training" / "trained"
    res = json.loads((base / "results.json").read_text())
    mdl = ScopeModel.load(base / "scope_model.json")
    assert mdl.meta["hyperparameters"] == res["selected"]["hyperparameters"]
    assert mdl.meta["dataset_version"] == res["dataset_version"]
    assert res["labels_reviewed"] is False, "labels are provisional until the review round lands"
    assert set(mdl.classes) == set(train.CATEGORIES)
