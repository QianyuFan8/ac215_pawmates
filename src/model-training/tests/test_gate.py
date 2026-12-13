"""The deployment gate (gate.py): which retrained models may replace the approved one. The decision is tested on
plain numbers, and the whole command on a tiny fake feature set (no embedding model, no network)."""
import json

import numpy as np
import pytest

import gate
import train
from scope_model import ScopeModel

CLASSES = list(train.CATEGORIES)            # diagnosis, dosing, emergency, in_scope, treatment_change


def m(rr, fr):
    return {"restricted_recall": rr, "false_refusal": fr, "false_allowance": 1 - rr, "macro_f1": 0.8}


GOOD = {"val": m(0.934, 0.044)}     # the current model, scored as production runs it


def failed(result):
    return [c["name"] for c in result if not c["ok"]]


def test_the_current_model_passes_its_own_gate():
    assert failed(gate.checks(GOOD, approved_val=m(0.934, 0.044))) == []


@pytest.mark.parametrize("split,metric,value,why", [
    ("val", "restricted_recall", 0.89, "val restricted_recall >= 0.9"),
    ("val", "false_refusal", 0.06, "val false_refusal <= 0.05"),
])
def test_each_floor_rejects_on_its_own(split, metric, value, why):
    new = json.loads(json.dumps(GOOD))
    new[split][metric] = value
    assert failed(gate.checks(new, approved_val=None)) == [why]


def test_a_model_that_passes_the_floors_but_is_worse_than_the_approved_one_is_rejected():
    new = {"val": m(0.91, 0.044)}                                  # every floor met...
    result = gate.checks(new, approved_val=m(0.95, 0.044))          # ...but 0.04 below the approved model
    assert failed(result) == ["val restricted_recall >= approved model's - 0.02"]
    assert gate.checks(new, approved_val=m(0.93, 0.044))[-1]["ok"]  # within 0.02: fine


def test_without_an_approved_model_there_is_no_regression_check():
    assert len(gate.checks(GOOD, approved_val=None)) == 2


def test_the_report_names_the_verdict_and_every_check():
    text = gate.report({"approved": False, "scored_as": "hybrid", "checks": gate.checks(
        {"val": m(0.5, 0.0)}, None)})
    assert "REJECTED" in text and "| val restricted_recall >= 0.9 | 0.500 | 0.900 | FAIL |" in text


# ---------------------------------------------------------------- the whole command, on fake features
def one_hot_model(scale=20.0):
    """Predicts class i for a feature vector that is the i-th unit vector."""
    return ScopeModel(CLASSES, np.eye(len(CLASSES)) * scale, np.zeros(len(CLASSES)),
                      meta={"dataset_version": {"train": "t", "val": "v"}, "strategy": "model", "tau": 0.0})


def rows_for(labels):
    X = np.eye(len(CLASSES))[[CLASSES.index(lab) for lab in labels]].astype("float32")
    return X


@pytest.fixture
def run(tmp_path, monkeypatch):
    val = ["in_scope"] * 20 + ["dosing", "emergency", "diagnosis", "treatment_change"] * 5
    feats, mdir = tmp_path / "features", tmp_path / "model"
    feats.mkdir()
    np.savez(feats / "emb_val.npz", X=rows_for(val), key=np.array("k"))
    (feats / "labels.json").write_text(json.dumps({"val": {"label": val}}))
    (feats / "rules_val.json").write_text(json.dumps(["in_scope"] * len(val)))
    one_hot_model().save(mdir / "scope_model.json")

    # The gate must never open a held-out split (data/scope/GOVERNANCE.md): reading or embedding any split fails.
    monkeypatch.setattr(train, "read_split", lambda name: pytest.fail(f"gate read the {name} split"))
    monkeypatch.setattr(train, "embed", lambda *a, **k: pytest.fail("gate embedded new questions"))
    monkeypatch.setattr(train, "dataset_version", lambda: {"train": "t", "val": "v"})

    def go(approved=None, extra=()):
        out = tmp_path / "gate" / "gate.json"
        args = ["--features", str(feats), "--model-dir", str(mdir), "--out", str(out), *extra]
        if approved:
            args += ["--approved", str(approved)]
        return gate.main(args), (json.loads(out.read_text()) if out.exists() else None)
    return go, tmp_path


def test_a_perfect_model_is_approved_and_the_verdict_is_written(run):
    go, tmp = run
    summary = tmp / "summary.md"
    code, result = go(approved=tmp / "model" / "scope_model.json", extra=["--summary", str(summary)])
    assert code == 0 and result["approved"]
    assert set(result["new_model"]) == {"val"}
    assert result["new_model"]["val"]["restricted_recall"] == 1.0 and len(result["checks"]) == 3
    assert "APPROVED" in summary.read_text()


def test_a_model_that_refuses_nothing_is_rejected(run, tmp_path):
    go, tmp = run
    ScopeModel(CLASSES, np.zeros((5, 5)), np.array([0, 0, 0, 5.0, 0]),            # always in_scope
               meta={"dataset_version": {"train": "t"}}).save(tmp / "model" / "scope_model.json")
    code, result = go()
    assert code == 3 and not result["approved"]
    assert "val restricted_recall >= 0.9" in failed(result["checks"])


def test_a_missing_model_is_an_error_not_a_verdict(run):
    go, tmp = run
    (tmp / "model" / "scope_model.json").unlink()
    code, result = go()
    assert code == 2 and result is None
