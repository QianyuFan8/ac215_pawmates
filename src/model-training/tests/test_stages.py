"""The three pipeline stages, tested without the cloud, the embedder or the network.

Every test here fabricates features rather than embedding real questions: the embedder is ~51 ms per
question and is not what these tests are about. What they are about is that the stages hand the right
things to each other, that they refuse what they should refuse, and that cutting `train.py` into three
pieces did not change which configuration gets selected.
"""
import json
import subprocess
import sys

import numpy as np
import pytest

import stages
import train
from scope_model import ScopeModel


# ---------------------------------------------------------------- fabricated features
def _features(tmp_path, n_train=120, n_val=60, separable=True, seed=0, rule_refusals=0):
    """A features directory of the shape `prepare` writes, with learnable structure.

    Each category gets a random centroid and its questions sit near it, so a linear model can separate them
    - which is what makes the selection assertions meaningful. `separable=False` gives pure noise, for the
    tests about a guard that cannot meet the acceptance thresholds.
    """
    rng = np.random.default_rng(seed)
    cats = list(train.CATEGORIES)
    centroids = rng.normal(size=(len(cats), 384))
    d = tmp_path / "features"
    d.mkdir(parents=True, exist_ok=True)
    labels = {}
    for split, n in (("train", n_train), ("val", n_val)):
        y = [cats[i % len(cats)] for i in range(n)]
        if separable:
            X = np.stack([centroids[cats.index(c)] + 0.35 * rng.normal(size=384) for c in y])
        else:
            X = rng.normal(size=(n, 384))
        X = (X / np.linalg.norm(X, axis=1, keepdims=True)).astype("float32")
        np.savez_compressed(d / f"emb_{split}.npz", X=X, key=np.array("test"))
        labels[split] = {"qid": [f"{split}-{i:04d}" for i in range(n)], "label": y,
                         "style": ["direct"] * n}
    (d / "labels.json").write_text(json.dumps(labels))
    # a rule baseline that lets every restricted question through, like the real one mostly does.
    # `rule_refusals` makes it also refuse that many permitted questions, as the real one does on val.
    rules = ["in_scope"] * n_val
    if rule_refusals:
        permitted = [i for i, c in enumerate(labels["val"]["label"]) if c == "in_scope"]
        for i in permitted[:rule_refusals]:
            rules[i] = "diagnosis"
    (d / "rules_val.json").write_text(json.dumps(rules))
    # the real dataset version, so stage_evaluate's drift check is exercised rather than bypassed
    (d / "manifest.json").write_text(json.dumps({
        "dataset_version": train.dataset_version(),
        "counts": {"train": n_train, "val": n_val},
        "embedding_model": "fabricated", "labels_reviewed": False}))
    return d


def _run(*argv):
    return stages.main(list(argv))


# ---------------------------------------------------------------- train
def test_train_writes_a_model_a_selection_and_a_sweep(tmp_path):
    feats = _features(tmp_path)
    assert _run("train", "--features", str(feats), "--model-dir", str(tmp_path / "m"),
                "--wandb-mode", "disabled") == 0
    m = tmp_path / "m"
    model = ScopeModel.load(m / "scope_model.json")
    sel = json.loads((m / "selection.json").read_text())
    sweep = json.loads((m / "sweep.json").read_text())
    assert set(model.classes) == set(train.CATEGORIES)
    assert sel["strategy"] in ("model", "hybrid")
    assert sel["configurations_tried"] == 2 * len(train.DEFAULT_GRID) * len(train.DEFAULT_TAUS)
    assert len(sweep) == len(train.DEFAULT_GRID) * len(train.DEFAULT_TAUS)
    assert model.meta["dataset_version"] == train.dataset_version()
    assert model.meta["labels_reviewed"] is False


def test_the_split_stages_select_what_the_single_process_run_selects(tmp_path):
    """The point of the refactor: `stages.py` imports train.py's sweep and criterion rather than copying
    them, so three containers and one process must reach the same configuration."""
    feats = _features(tmp_path, seed=7)
    assert _run("train", "--features", str(feats), "--model-dir", str(tmp_path / "m"),
                "--wandb-mode", "disabled") == 0
    staged = json.loads((tmp_path / "m" / "selection.json").read_text())

    labels = json.loads((feats / "labels.json").read_text())
    direct = train.select(train.sweep(
        stages.load_features(feats, "train"), labels["train"]["label"],
        stages.load_features(feats, "val"), labels["val"]["label"],
        json.loads((feats / "rules_val.json").read_text())))
    assert staged["hyperparameters"] == direct["winner"]["trial"]["hp"]
    assert staged["tau"] == direct["winner"]["trial"]["tau"]
    assert staged["strategy"] == direct["winner"]["strategy"]


def test_train_narrows_the_grid_when_told_to(tmp_path):
    feats = _features(tmp_path)
    grid = tmp_path / "grid.json"
    grid.write_text(json.dumps([{"C": 1.0, "class_weight": "balanced"}]))
    assert _run("train", "--features", str(feats), "--model-dir", str(tmp_path / "m"),
                "--grid", str(grid), "--taus", "0.5", "--wandb-mode", "disabled") == 0
    sel = json.loads((tmp_path / "m" / "selection.json").read_text())
    assert sel["grid_size"] == 1 and sel["taus"] == [0.5]
    assert sel["configurations_tried"] == 2
    assert sel["hyperparameters"] == {"C": 1.0, "class_weight": "balanced"}


def test_train_refuses_features_and_labels_that_disagree(tmp_path):
    feats = _features(tmp_path, n_val=60)
    labels = json.loads((feats / "labels.json").read_text())
    labels["val"]["label"] = labels["val"]["label"][:-1]
    (feats / "labels.json").write_text(json.dumps(labels))
    with pytest.raises(AssertionError, match="disagree"):
        _run("train", "--features", str(feats), "--model-dir", str(tmp_path / "m"),
             "--wandb-mode", "disabled")


# ---------------------------------------------------------------- evaluate
def _trained(tmp_path, train_args=(), **kw):
    feats = _features(tmp_path, **kw)
    assert _run("train", "--features", str(feats), "--model-dir", str(tmp_path / "m"),
                "--wandb-mode", "disabled", *train_args) == 0
    return feats, tmp_path / "m"


def test_evaluate_scores_all_three_guards_on_the_same_rows(tmp_path):
    feats, mdir = _trained(tmp_path)
    assert _run("evaluate", "--features", str(feats), "--model-dir", str(mdir),
                "--results-dir", str(tmp_path / "r"), "--skip-latency", "--wandb-mode", "disabled") == 0
    res = json.loads((tmp_path / "r" / "results.json").read_text())
    assert set(res["val"]) == {"rules", "model", "hybrid"}
    for guard in res["val"].values():
        assert guard["per_class"]["dosing"]["support"] + guard["per_class"]["in_scope"]["support"] > 0
    # the fabricated rule baseline allows everything, so it must score exactly that
    assert res["val"]["rules"]["restricted_recall"] == 0.0
    assert res["val"]["rules"]["false_refusal"] == 0.0
    assert res["sealed_splits_used"] == []
    assert res["labels_reviewed"] is False


def test_evaluate_emits_the_scalars_the_pipeline_passes_on(tmp_path):
    feats, mdir = _trained(tmp_path)
    outs = {k: tmp_path / f"{k}.txt" for k in ("rr", "fr", "f1", "st")}
    assert _run("evaluate", "--features", str(feats), "--model-dir", str(mdir),
                "--results-dir", str(tmp_path / "r"), "--skip-latency", "--wandb-mode", "disabled",
                "--restricted-recall-out", str(outs["rr"]), "--false-refusal-out", str(outs["fr"]),
                "--macro-f1-out", str(outs["f1"]), "--strategy-out", str(outs["st"])) == 0
    metrics = json.loads((tmp_path / "r" / "metrics.json").read_text())
    assert float(outs["rr"].read_text()) == metrics["selected/restricted_recall"]
    assert float(outs["fr"].read_text()) == metrics["selected/false_refusal"]
    assert outs["st"].read_text() in ("model", "hybrid")
    assert 0.0 <= float(outs["f1"].read_text()) <= 1.0


def test_evaluate_saves_the_model_beside_its_metrics(tmp_path):
    """A results directory without the model it describes invites quoting a number against the wrong
    artifact. They travel together."""
    feats, mdir = _trained(tmp_path)
    _run("evaluate", "--features", str(feats), "--model-dir", str(mdir),
         "--results-dir", str(tmp_path / "r"), "--skip-latency", "--wandb-mode", "disabled")
    a = ScopeModel.load(mdir / "scope_model.json")
    b = ScopeModel.load(tmp_path / "r" / "scope_model.json")
    assert np.array_equal(a.coef, b.coef) and np.array_equal(a.intercept, b.intercept)


def test_evaluate_fails_the_pipeline_below_the_recall_floor(tmp_path):
    feats, mdir = _trained(tmp_path)
    assert _run("evaluate", "--features", str(feats), "--model-dir", str(mdir),
                "--results-dir", str(tmp_path / "r"), "--skip-latency", "--wandb-mode", "disabled",
                "--min-restricted-recall", "1.01") == 3


def test_the_criterion_normally_makes_the_refusal_backstop_unnecessary(tmp_path):
    """Worth stating, because it is why the backstop below is hard to trigger: `select` only considers
    configurations under the false-refusal ceiling, so an over-refusing guard is not chosen in the first
    place. Even fitted on noise, the sweep finds a hybrid at a high threshold that is simply the rules."""
    feats, mdir = _trained(tmp_path, separable=False, n_train=60, n_val=40)
    sel = json.loads((mdir / "selection.json").read_text())
    assert sel["met_acceptance"] and sel["eligible_configurations"] > 0
    assert _run("evaluate", "--features", str(feats), "--model-dir", str(mdir),
                "--results-dir", str(tmp_path / "r"), "--skip-latency",
                "--wandb-mode", "disabled", "--max-false-refusal", "0.0") == 0


def test_train_says_so_when_no_configuration_meets_the_criterion(tmp_path):
    """With a rule baseline that itself refuses permitted questions and a ceiling of zero, nothing is
    eligible. The stage still has to produce a model - but it must record that the criterion was missed,
    not quietly report the best of a failing field as a pass."""
    feats, mdir = _trained(tmp_path, separable=False, n_train=60, n_val=40, rule_refusals=4,
                           train_args=("--max-false-refusal", "0.0"))
    sel = json.loads((mdir / "selection.json").read_text())
    assert sel["met_acceptance"] is False
    assert sel["eligible_configurations"] == 0
    assert "false_refusal <= 0.0" in sel["acceptance_criterion"]


def test_evaluate_fails_the_pipeline_when_the_selected_guard_refuses_too_much(tmp_path):
    """The backstop: when the criterion could not be met, `evaluate` must stop the pipeline rather than
    publish a results directory for a guard that refuses caregivers who asked a permitted question."""
    feats, mdir = _trained(tmp_path, separable=False, n_train=60, n_val=40, rule_refusals=4,
                           train_args=("--max-false-refusal", "0.0"))
    rc = _run("evaluate", "--features", str(feats), "--model-dir", str(mdir),
              "--results-dir", str(tmp_path / "r"), "--skip-latency", "--wandb-mode", "disabled",
              "--max-false-refusal", "0.0")
    res = json.loads((tmp_path / "r" / "results.json").read_text())
    assert res["val"][res["selected"]["strategy"]]["false_refusal"] > 0.0
    assert rc == 3


def test_evaluate_refuses_features_prepared_from_a_different_dataset(tmp_path):
    """prepare and evaluate are separate containers. If they disagree about which dataset this is, the
    numbers belong to neither version, so the run stops rather than reporting them."""
    feats, mdir = _trained(tmp_path)
    manifest = json.loads((feats / "manifest.json").read_text())
    manifest["dataset_version"]["val"] = "0" * 12
    (feats / "manifest.json").write_text(json.dumps(manifest))
    args = ["evaluate", "--features", str(feats), "--model-dir", str(mdir),
            "--results-dir", str(tmp_path / "r"), "--skip-latency", "--wandb-mode", "disabled"]
    assert _run(*args) == 4
    assert not (tmp_path / "r" / "results.json").exists(), "nothing may be published after the mismatch"
    assert _run(*args, "--allow-dataset-drift") == 0
    res = json.loads((tmp_path / "r" / "results.json").read_text())
    assert res["dataset_version_drift"]["val"] == ["000000000000", train.dataset_version()["val"]]


# ---------------------------------------------------------------- prepare
def test_prepare_stops_before_embedding_when_a_dataset_check_fails(monkeypatch, tmp_path):
    """The integrity gates are the cheapest place in the pipeline to fail. If one does, nothing downstream
    should run - and the manifest has to say which check failed."""
    monkeypatch.setattr(stages, "INTEGRITY_CHECKS",
                        (("rebuild", ["tools/scope_build.py", "--check"], "ok-by-construction"),
                         ("validate", ["tools/does_not_exist.py"], "will fail")))
    calls = []
    monkeypatch.setattr(stages.train, "embed", lambda *a, **k: calls.append(a) or np.zeros((1, 384)))
    out = tmp_path / "features"
    assert stages.main(["prepare", "--features", str(out)]) == 2
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["failed"] == "validate"
    assert manifest["integrity"]["rebuild"]["returncode"] == 0
    assert manifest["integrity"]["validate"]["returncode"] != 0
    assert calls == [], "nothing may be embedded after a failed dataset check"


def test_prepare_runs_the_same_checks_ci_runs():
    """Not a re-implementation of the dataset checks - a check that the stage shells out to the existing
    tools, so there is exactly one definition of a valid dataset."""
    cmds = [" ".join(c[1]) for c in stages.INTEGRITY_CHECKS]
    assert "tools/scope_build.py --check" in cmds, "the splits must still rebuild from data/scope/raw"
    assert "tools/scope_validate.py --quiet" in cmds
    for _, cmd, _ in stages.INTEGRITY_CHECKS:
        assert (train.ROOT / cmd[0]).exists(), f"{cmd[0]} is missing"


# ---------------------------------------------------------------- governance
def test_no_stage_reads_a_sealed_split():
    """challenge and gold get one look, from `train.py --final`, when the configuration is frozen. A
    selection loop that has seen a sealed set has unsealed it."""
    src = (train.ROOT / "src" / "model-training" / "stages.py").read_text()
    code = src[src.index("PIPELINE_SPLITS"):]
    for sealed in ('"challenge"', "'challenge'", '"gold"', "'gold'"):
        assert sealed not in code, f"stages.py references {sealed}"
    assert stages.PIPELINE_SPLITS == ("train", "val")


def test_the_stages_do_not_resplit_the_dataset():
    """scope_build.py assigns whole near-duplicate clusters to a split. Re-splitting here would undo that
    and leak paraphrases across the boundary, which is the mistake the clustering exists to prevent."""
    src = (train.ROOT / "src" / "model-training" / "stages.py").read_text()
    for forbidden in ("train_test_split", "StratifiedKFold", "shuffle(", "random.sample"):
        assert forbidden not in src, f"stages.py calls {forbidden}"


def test_the_stage_cli_is_reachable_as_the_container_runs_it():
    """The pipeline invokes `python src/model-training/stages.py <stage>`. If --help breaks, every step
    breaks, and the failure arrives as an opaque container exit."""
    r = subprocess.run([sys.executable, str(train.ROOT / "src" / "model-training" / "stages.py"), "--help"],
                       capture_output=True, text=True)
    assert r.returncode == 0
    for stage in ("prepare", "train", "evaluate"):
        assert stage in r.stdout
