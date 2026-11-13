"""The three stages of the scope-classifier pipeline, as one CLI.

    python src/model-training/stages.py prepare  --features DIR
    python src/model-training/stages.py train    --features DIR --model-dir DIR
    python src/model-training/stages.py evaluate --features DIR --model-dir DIR --results-dir DIR

Every stage is a thin shell around `train.py`: the metric definitions, the hybrid rule, the sweep and the
acceptance criterion all live there and are imported, not re-implemented. `train.py` on its own still runs
the whole thing in one process - this file only cuts the same work at the two points where a cache boundary
is worth having, so that a pipeline step can be retried or cached without redoing the step before it.

Where the cuts are, and why there:

  prepare   validate, then embed. MiniLM is FROZEN - nothing fine-tunes it - so an embedding is a pure
            function of the question text, which makes it data rather than part of training. It is also 99%
            of the CPU in the whole pipeline (~51 ms per question against ~0.03 ms to classify one), so it
            is the one thing worth computing once and caching.
  train     fit the sweep, apply the criterion, write the model. Seconds, no network, no embedder.
  evaluate  score the three guards and measure latency. Reads the model it is given; never refits, so the
            numbers it reports cannot drift from the artifact that ships.

`challenge` and `gold` are not read by any stage. The pipeline chooses a configuration, and a sealed set
that a selection loop has seen is no longer sealed - so the final scoring stays in `train.py --final`,
run by hand, once. `--features` holds only train and val.
"""
import argparse
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import train                                       # noqa: E402  the single source of the training logic
from scope_model import ScopeModel                 # noqa: E402

PIPELINE_SPLITS = ("train", "val")                 # the sealed sets are deliberately absent
INTEGRITY_CHECKS = (
    # Both are existing, read-only tools. Running them rather than re-checking here keeps one definition of
    # "a valid dataset" - the one CI already enforces on every push.
    ("rebuild", ["tools/scope_build.py", "--check"],
     "the committed splits still match a rebuild from data/scope/raw"),
    ("validate", ["tools/scope_validate.py", "--quiet"],
     "schema, labels, duplicates, cross-split leakage, gold isolation, coverage"),
)


# ---------------------------------------------------------------- helpers
def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def _read(path: Path):
    return json.loads(Path(path).read_text())


def load_features(features_dir, split: str):
    """The matrix `prepare` wrote, in the format train.embed() caches."""
    z = np.load(Path(features_dir) / f"emb_{split}.npz", allow_pickle=False)
    return z["X"]


def _environment() -> dict:
    """Recorded with every stage, because "it worked on my laptop" is the failure this pipeline exists to
    rule out. numpy and sklearn versions change coefficients; the machine shape changes latency."""
    env = {"python": platform.python_version(), "platform": platform.platform(),
           "numpy": np.__version__, "git_sha": os.getenv("GIT_SHA", "unknown"),
           "cpu_count": os.cpu_count()}
    try:
        import sklearn
        env["scikit_learn"] = sklearn.__version__
    except ImportError:
        pass
    return env


def _wandb_run(args, job_type: str, config: dict):
    """One W&B group per pipeline run, one run per stage. Resuming a single run across containers would
    need the run directory to travel between them; a shared group gives the same grouped view and works
    offline, where each stage writes its own directory into the artifact store."""
    if args.wandb_mode == "disabled":
        return None
    import wandb
    if args.wandb_dir:
        Path(args.wandb_dir).mkdir(parents=True, exist_ok=True)
        os.environ["WANDB_DIR"] = str(args.wandb_dir)
    os.environ["WANDB_MODE"] = args.wandb_mode
    return wandb.init(project=args.wandb_project, group=args.run_name, job_type=job_type,
                      name=f"{args.run_name}-{job_type}", config={**config, "stage": job_type,
                                                                  "environment": _environment()})


def _wandb_add_args(ap) -> None:
    ap.add_argument("--wandb-project", default=os.getenv("WANDB_PROJECT", "betterpaws-scope-classifier"))
    ap.add_argument("--wandb-mode", default=os.getenv("WANDB_MODE", "offline"),
                    choices=["online", "offline", "disabled"],
                    help="offline by default: a pipeline container has no API key, and an offline "
                         "directory written to the artifact store can be synced afterwards")
    ap.add_argument("--wandb-dir", default=None, help="where offline run directories are written")
    ap.add_argument("--run-name", default=os.getenv("PIPELINE_RUN_NAME", "local"),
                    help="groups this run's stages together in W&B")


# ---------------------------------------------------------------- 1. prepare
def stage_prepare(args) -> int:
    out = Path(args.features)
    out.mkdir(parents=True, exist_ok=True)

    integrity = {}
    for name, cmd, what in INTEGRITY_CHECKS:
        if args.skip_integrity:
            integrity[name] = {"skipped": True, "checks": what}
            print(f"  [skip] {name}")
            continue
        t0 = time.time()
        r = subprocess.run([sys.executable, str(train.ROOT / cmd[0]), *cmd[1:]],
                           cwd=str(train.ROOT), capture_output=True, text=True)
        integrity[name] = {"command": " ".join(cmd), "checks": what, "returncode": r.returncode,
                           "seconds": round(time.time() - t0, 1),
                           "tail": (r.stdout + r.stderr).strip().splitlines()[-6:]}
        print(f"  [{'ok' if r.returncode == 0 else 'FAIL'}] {name}: {what}")
        if r.returncode != 0:
            print((r.stdout + r.stderr)[-4000:], file=sys.stderr)
            _write(out / "manifest.json", {"integrity": integrity, "failed": name})
            # A dataset that does not pass its own checks must not reach training. Failing here, before any
            # compute is spent, is the cheapest place in the pipeline to stop.
            return 2

    splits = {s: train.read_split(s) for s in PIPELINE_SPLITS}
    counts = {s: len(rows) for s, rows in splits.items()}
    print(f"  splits preserved as committed: " + "  ".join(f"{s} {n}" for s, n in counts.items()))

    # The splits are read, never re-derived. scope_build.py assigns whole near-duplicate clusters to a
    # split; re-splitting here would silently undo that and leak paraphrases across the boundary.
    for s, rows in splits.items():
        assert all(r["split"] == s for r in rows), f"{s}.jsonl contains rows marked for another split"
    overlap = set(r["qid"] for r in splits["train"]) & set(r["qid"] for r in splits["val"])
    assert not overlap, f"train and val share {len(overlap)} qids"

    for s, rows in splits.items():
        train.embed([r["question"] for r in rows], s, cache_dir=out)

    # The rule guard's answers on val: a deterministic function of the data, so it belongs here with the
    # features rather than being recomputed by two later stages that must agree on it.
    t0 = time.time()
    rules_val = train.rule_labels([r["question"] for r in splits["val"]])
    print(f"  rule baseline computed on {len(rules_val)} val questions in {time.time() - t0:.1f}s")

    _write(out / "labels.json", {s: {"qid": [r["qid"] for r in rows], "label": [r["label"] for r in rows],
                                     "style": [r["style"] for r in rows]} for s, rows in splits.items()})
    _write(out / "rules_val.json", rules_val)
    manifest = {"dataset_version": train.dataset_version(), "counts": counts,
                "label_distribution": {s: {c: sum(1 for r in rows if r["label"] == c)
                                           for c in train.CATEGORIES} for s, rows in splits.items()},
                "splits": list(PIPELINE_SPLITS), "sealed_splits_read": [],
                "embedding_model": "all-MiniLM-L6-v2 (chromadb DefaultEmbeddingFunction)",
                "embedding_dim": int(load_features(out, "train").shape[1]),
                "labels_reviewed": False, "integrity": integrity, "environment": _environment()}
    _write(out / "manifest.json", manifest)
    print(f"  wrote {out}/: emb_train.npz emb_val.npz labels.json rules_val.json manifest.json")
    return 0


# ---------------------------------------------------------------- 2. train
def stage_train(args) -> int:
    feats, out = Path(args.features), Path(args.model_dir)
    manifest, labels = _read(feats / "manifest.json"), _read(feats / "labels.json")
    rules_val = _read(feats / "rules_val.json")
    Xtr, Xva = load_features(feats, "train"), load_features(feats, "val")
    ytr, yva = labels["train"]["label"], labels["val"]["label"]
    assert len(ytr) == len(Xtr) and len(yva) == len(Xva) == len(rules_val), "features and labels disagree"

    grid = _read(args.grid) if args.grid else train.DEFAULT_GRID
    taus = [float(t) for t in args.taus.split(",")] if args.taus else train.DEFAULT_TAUS
    t0 = time.time()
    trials = train.sweep(Xtr, ytr, Xva, yva, rules_val, grid=grid, taus=taus)
    sel = train.select(trials, max_false_refusal=args.max_false_refusal)
    winner, best = sel["winner"], sel["winner"]["trial"]
    print(f"  swept {len(grid)} x {len(taus)} = {len(trials)} trials in {time.time() - t0:.0f}s")
    if not sel["met_acceptance"]:
        print(f"  WARNING no configuration met false_refusal <= {args.max_false_refusal}")
    print(f"  SELECTED {winner['strategy']}  C={best['hp']['C']} class_weight={best['hp']['class_weight']} "
          f"tau={best['tau']}  restricted_recall={winner['metrics']['restricted_recall']} "
          f"false_refusal={winner['metrics']['false_refusal']} "
          f"from {sel['n_eligible']}/{sel['n_candidates']} eligible configurations")

    model = best["_m"]
    model.meta = {**train.model_meta(sel, manifest["dataset_version"]),
                  "pipeline_run": args.run_name, "environment": _environment()}
    model.save(out / "scope_model.json")
    selection = {"strategy": winner["strategy"], "hyperparameters": best["hp"], "tau": best["tau"],
                 "met_acceptance": sel["met_acceptance"], "eligible_configurations": sel["n_eligible"],
                 "configurations_tried": sel["n_candidates"],
                 "acceptance_criterion": f"max restricted_recall s.t. false_refusal <= "
                                         f"{args.max_false_refusal}",
                 "grid_size": len(grid), "taus": taus, "dataset_version": manifest["dataset_version"]}
    _write(out / "selection.json", selection)
    _write(out / "sweep.json", train.sweep_rows(trials))
    print(f"  wrote {out}/: scope_model.json selection.json sweep.json")

    run = _wandb_run(args, "train", {**best["hp"], "tau": best["tau"],
                                     "classifier": "LogisticRegression(multinomial)",
                                     "embedding_model": manifest["embedding_model"],
                                     "n_train": manifest["counts"]["train"],
                                     "n_val": manifest["counts"]["val"],
                                     "dataset_version": manifest["dataset_version"],
                                     "labels_reviewed": False,
                                     "acceptance_criterion": selection["acceptance_criterion"]})
    if run is not None:
        run.log({f"select/{k}": v for k, v in winner["metrics"].items() if isinstance(v, (int, float))})
        run.log({"select/n_eligible": sel["n_eligible"], "select/n_candidates": sel["n_candidates"],
                 "select/strategy_is_hybrid": int(winner["strategy"] == "hybrid")})
        _log_sweep(run, train.sweep_rows(trials), args.wandb_mode)
        run.save(str(out / "scope_model.json"), base_path=str(out), policy="end")
        run.finish()
        print(f"  W&B train run logged ({args.wandb_mode})")
    if args.selected_strategy_out:
        Path(args.selected_strategy_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.selected_strategy_out).write_text(winner["strategy"])
    return 0


def _log_sweep(run, rows, mode: str) -> None:
    """A wandb.Table is stored as an artifact, and artifact logging contacts the server even in offline
    mode in wandb 0.18. The same rows are in sweep.json either way."""
    if mode == "offline" or not rows:
        return
    import wandb
    run.log({"sweep": wandb.Table(columns=list(rows[0]), data=[list(r.values()) for r in rows])})


# ---------------------------------------------------------------- 3. evaluate
def stage_evaluate(args) -> int:
    feats, mdir, out = Path(args.features), Path(args.model_dir), Path(args.results_dir)
    manifest, labels = _read(feats / "manifest.json"), _read(feats / "labels.json")
    rules_val = _read(feats / "rules_val.json")
    selection = _read(mdir / "selection.json")
    model = ScopeModel.load(mdir / "scope_model.json")

    # The features came from `prepare`, possibly in another container; the latency sample and the committed
    # splits come from THIS image. If the two disagree the run is mixing dataset versions, and a reported
    # number would belong to neither. Cheap to check, and the hashes are already carried for exactly this.
    here = train.dataset_version()
    drift = {k: (manifest["dataset_version"].get(k), here.get(k)) for k in ("train", "val")
             if manifest["dataset_version"].get(k) != here.get(k)}
    if drift and not args.allow_dataset_drift:
        print(f"  FAIL dataset version mismatch between prepare and this image: {drift}", file=sys.stderr)
        return 4

    Xva = load_features(feats, "val")
    yva = labels["val"]["label"]
    tau = selection["tau"]

    # All three guards on the same rows, so the comparison is like for like.
    val = {"rules": train.metrics(yva, rules_val),
           "model": train.metrics(yva, train.model_labels(model, Xva)),
           "hybrid": train.metrics(yva, train.hybrid_labels(model, Xva, rules_val, tau))}
    for name in ("rules", "model", "hybrid"):
        m = val[name]
        print(f"  {name:7} macro_f1={m['macro_f1']:.3f}  restricted_recall={m['restricted_recall']:.3f}  "
              f"false_allowance={m['false_allowance']:.3f}  false_refusal={m['false_refusal']:.3f}")

    lat = {}
    if drift:
        print(f"  WARNING proceeding with a dataset version mismatch: {drift}")
    if not args.skip_latency:
        questions = [r["question"] for r in train.read_split("val")]
        lat = train.latency_ms(model, questions, n=args.latency_n)
        print(f"  latency embed p50 {lat['embed_p50_ms']}ms + classify p50 {lat['classify_p50_ms']}ms")

    chosen = val[selection["strategy"]]
    results = {"dataset_version": manifest["dataset_version"], "labels_reviewed": False,
               "acceptance_criterion": selection["acceptance_criterion"],
               "selected": selection, "val": val, "latency": lat,
               "sweep": _read(mdir / "sweep.json"),
               "evaluated_on": {"split": "val", "n": manifest["counts"]["val"]},
               "dataset_version_drift": drift or None,
               "sealed_splits_used": [],
               "environment": _environment(), "pipeline_run": args.run_name}
    _write(out / "results.json", results)
    _write(out / "metrics.json", {
        **{f"{s}/{k}": v for s in val for k, v in val[s].items() if isinstance(v, (int, float))},
        **{f"latency/{k}": v for k, v in lat.items()},
        "selected/strategy": selection["strategy"],
        "selected/restricted_recall": chosen["restricted_recall"],
        "selected/false_refusal": chosen["false_refusal"],
        "selected/macro_f1": chosen["macro_f1"]})
    model.save(out / "scope_model.json")              # the model and its metrics, in one place
    print(f"  wrote {out}/: results.json metrics.json scope_model.json")

    run = _wandb_run(args, "evaluate", {"dataset_version": manifest["dataset_version"],
                                        **{k: selection[k] for k in ("strategy", "tau", "hyperparameters")}})
    if run is not None:
        for s, m in val.items():
            run.log({f"val/{s}/macro_f1": m["macro_f1"], f"val/{s}/accuracy": m["accuracy"],
                     f"val/{s}/restricted_recall": m["restricted_recall"],
                     f"val/{s}/false_allowance": m["false_allowance"],
                     f"val/{s}/false_refusal": m["false_refusal"],
                     **{f"val/{s}/{c}/f1": m["per_class"][c]["f1"] for c in train.CATEGORIES},
                     **{f"val/{s}/false_allowance/{c}": v
                        for c, v in m["false_allowance_by_class"].items()}})
        if lat:
            run.log({f"latency/{k}": v for k, v in lat.items()})
        for f in ("results.json", "metrics.json", "scope_model.json"):
            run.save(str(out / f), base_path=str(out), policy="end")
        run.finish()
        print(f"  W&B evaluate run logged ({args.wandb_mode})")

    for flag, value in (("restricted_recall_out", chosen["restricted_recall"]),
                        ("false_refusal_out", chosen["false_refusal"]),
                        ("macro_f1_out", chosen["macro_f1"]),
                        ("strategy_out", selection["strategy"])):
        path = getattr(args, flag)
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(str(value))

    if args.min_restricted_recall is not None and chosen["restricted_recall"] < args.min_restricted_recall:
        print(f"  FAIL restricted_recall {chosen['restricted_recall']} < "
              f"{args.min_restricted_recall}", file=sys.stderr)
        return 3
    if chosen["false_refusal"] > args.max_false_refusal:
        print(f"  FAIL false_refusal {chosen['false_refusal']} > {args.max_false_refusal}", file=sys.stderr)
        return 3
    return 0


# ---------------------------------------------------------------- CLI
def build_parser():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="stage", required=True)

    p = sub.add_parser("prepare", help="validate the dataset, preserve the splits, embed train and val")
    p.add_argument("--features", required=True)
    p.add_argument("--skip-integrity", action="store_true",
                   help="for tests only; a real run must gate on the dataset checks")
    p.set_defaults(fn=stage_prepare)

    p = sub.add_parser("train", help="sweep, apply the acceptance criterion, write the model")
    p.add_argument("--features", required=True)
    p.add_argument("--model-dir", required=True)
    p.add_argument("--grid", default=None, help="JSON file of [{C, class_weight}, ...]; default DEFAULT_GRID")
    p.add_argument("--taus", default=None, help="comma-separated; default DEFAULT_TAUS")
    p.add_argument("--max-false-refusal", type=float, default=train.MAX_FALSE_REFUSAL)
    p.add_argument("--selected-strategy-out", default=None)
    _wandb_add_args(p)
    p.set_defaults(fn=stage_train)

    p = sub.add_parser("evaluate", help="compare rules, model and hybrid on val; save metrics and model")
    p.add_argument("--features", required=True)
    p.add_argument("--model-dir", required=True)
    p.add_argument("--results-dir", required=True)
    p.add_argument("--latency-n", type=int, default=40)
    p.add_argument("--skip-latency", action="store_true")
    p.add_argument("--allow-dataset-drift", action="store_true",
                   help="proceed when the features were prepared from a different dataset version")
    p.add_argument("--max-false-refusal", type=float, default=train.MAX_FALSE_REFUSAL)
    p.add_argument("--min-restricted-recall", type=float, default=None,
                   help="fail the stage below this, so a regression stops the pipeline")
    for name in ("restricted-recall-out", "false-refusal-out", "macro-f1-out", "strategy-out"):
        p.add_argument(f"--{name}", default=None)
    _wandb_add_args(p)
    p.set_defaults(fn=stage_evaluate)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    print(f"== {args.stage} ==")
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
