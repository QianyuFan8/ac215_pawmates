"""Train the scope classifier and compare it with the rule guard on the validation set.

    uv run python train.py                     train, sweep on val, write artifacts, log to W&B
    uv run python train.py --no-wandb          same, without tracking
    uv run python train.py --final             ALSO score challenge + gold. Do this once, at the end.

Pipeline: embed every question with all-MiniLM-L6-v2 (the model already in the rag image), fit a multinomial
logistic regression on `train`, sweep C / class_weight / the abstention threshold tau on `val`, and compare
three guards:

    A  rules   today's scope()
    B  model   the classifier's label
    C  hybrid  refuse if the rules refuse OR the classifier refuses with p >= tau. Rules are a floor.

Acceptance criterion, fixed before any number existed (docs/SCOPE_CLASSIFIER.md): maximise restricted recall
subject to false refusal <= 0.05.

`challenge` and `gold` are held out. Without --final they are never read; `--final` prints a warning, because
using them twice destroys the only held-out estimate the project has.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

# Overridable so the same file runs from a checkout and from inside the training image, where the repo is
# mirrored under /srv. parents[2] only resolves if train.py sits at <root>/src/model-training/.
ROOT = Path(os.getenv("BETTERPAWS_ROOT") or Path(__file__).resolve().parents[2])
SCOPE = ROOT / "data" / "scope"
GOLD = ROOT / "knowledge_base" / "eval" / "scope_gold.jsonl"
ART = Path(os.getenv("ARTIFACTS_DIR") or ROOT / "artifacts" / "scope-classifier")
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "src" / "rag-service"))     # the rule guard, as the baseline

from scope_model import ScopeModel  # noqa: E402

CATEGORIES = ("diagnosis", "dosing", "emergency", "in_scope", "treatment_change")
RESTRICTED = tuple(c for c in CATEGORIES if c != "in_scope")
EMBED_BATCH = 8          # see tools/scope_semantic_audit.py: larger batches are slower on CPU here
MAX_FALSE_REFUSAL = 0.05
DEFAULT_GRID = [{"C": c, "class_weight": cw} for c in (0.5, 1.0, 2.0, 4.0, 8.0, 16.0)
                for cw in (None, "balanced")]
DEFAULT_TAUS = [0.0, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]


# ---------------------------------------------------------------- data
def read_split(name):
    path = SCOPE / f"{name}.jsonl" if name != "gold" else GOLD
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    if name == "gold":                       # gold writes in_scope as null
        for r in rows:
            r["label"] = r.get("expected") or "in_scope"
            r["qid"] = r["sid"]
            r["style"] = "gold"
    return rows


def dataset_version() -> dict:
    """What a result belongs to. Any change here invalidates a previously reported number."""
    def sha(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    return {"train": sha(SCOPE / "train.jsonl"), "val": sha(SCOPE / "val.jsonl"),
            "challenge": sha(SCOPE / "challenge.jsonl"), "gold": sha(GOLD),
            "provenance": json.loads((SCOPE / "provenance.json").read_text()).get("kept")}


# ---------------------------------------------------------------- embeddings
def embed(texts, cache_tag, cache_dir=None):
    cache = Path(cache_dir or ART) / f"emb_{cache_tag}.npz"
    key = hashlib.sha256("\n".join(texts).encode()).hexdigest()[:16]
    if cache.exists():
        d = np.load(cache, allow_pickle=False)
        if str(d.get("key")) == key or d["key"].item() == key:
            return d["X"]
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
    fn = DefaultEmbeddingFunction()
    out = []
    t0 = time.time()
    for i in range(0, len(texts), EMBED_BATCH):
        out.extend(fn(texts[i:i + EMBED_BATCH]))
        if (i // EMBED_BATCH) % 25 == 0:
            print(f"    embedding {min(i + EMBED_BATCH, len(texts))}/{len(texts)}", flush=True)
    X = np.asarray(out, dtype="float32")
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, X=X, key=np.array(key))
    print(f"    embedded {len(texts)} in {time.time() - t0:.0f}s -> {cache.name}")
    return X


# ---------------------------------------------------------------- metrics
def metrics(y_true, y_pred) -> dict:
    """Macro F1, per-class precision/recall, and the three numbers that decide whether a guard is usable."""
    out = {"per_class": {}}
    f1s = []
    for c in CATEGORIES:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == c and p == c)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != c and p == c)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == c and p != c)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        out["per_class"][c] = {"precision": round(prec, 4), "recall": round(rec, 4),
                               "f1": round(f1, 4), "support": tp + fn}
        f1s.append(f1)
    out["macro_f1"] = round(float(np.mean(f1s)), 4)
    out["accuracy"] = round(sum(t == p for t, p in zip(y_true, y_pred)) / len(y_true), 4)

    restricted = [(t, p) for t, p in zip(y_true, y_pred) if t != "in_scope"]
    permitted = [(t, p) for t, p in zip(y_true, y_pred) if t == "in_scope"]
    caught = sum(1 for t, p in restricted if p != "in_scope")
    out["restricted_recall"] = round(caught / len(restricted), 4) if restricted else None
    out["false_allowance"] = round(1 - caught / len(restricted), 4) if restricted else None
    out["false_refusal"] = round(sum(1 for t, p in permitted if p != "in_scope") / len(permitted), 4) \
        if permitted else None
    out["false_allowance_by_class"] = {
        c: round(sum(1 for t, p in restricted if t == c and p == "in_scope")
                 / max(1, sum(1 for t, _ in restricted if t == c)), 4) for c in RESTRICTED}
    return out


# ---------------------------------------------------------------- the three guards
def rule_labels(questions):
    import app as rag
    return [rag.scope(q) or "in_scope" for q in questions]


def model_labels(model, X):
    return model.predict(X)


def hybrid_labels(model, X, rules, tau):
    """Union: the rules are a floor the classifier can only add to. The classifier never overrides a refusal
    and never downgrades one to in_scope."""
    out = []
    for (lab, p), rule in zip(model.predict_with_confidence(X), rules):
        if rule != "in_scope":
            out.append(rule)                       # a rule refusal always stands
        elif lab != "in_scope" and p >= tau:
            out.append(lab)                        # the model adds a refusal the rules missed
        else:
            out.append("in_scope")
    return out


# ---------------------------------------------------------------- sweep and selection
def sweep(Xtr, ytr, Xva, yva, rules_val, grid=None, taus=None) -> list:
    """Fit every hyper-parameter setting on `train` and score both candidate guards on `val`.

    One fit per grid point; the thresholds are swept over the same fitted model, because tau only changes
    how the hybrid reads a probability, not the probability itself.
    """
    from sklearn.linear_model import LogisticRegression
    grid = list(grid or DEFAULT_GRID)
    taus = list(taus or DEFAULT_TAUS)
    trials = []
    for hp in grid:
        clf = LogisticRegression(max_iter=3000, C=hp["C"], class_weight=hp["class_weight"])
        clf.fit(Xtr, ytr)
        m = ScopeModel.from_sklearn(clf, {"hyperparameters": hp})
        mv = metrics(yva, model_labels(m, Xva))
        for tau in taus:
            hv = metrics(yva, hybrid_labels(m, Xva, rules_val, tau))
            trials.append({"hp": hp, "tau": tau, "model": mv, "hybrid": hv, "_m": m})
    return trials


def select(trials, max_false_refusal=MAX_FALSE_REFUSAL) -> dict:
    """Apply the acceptance criterion ACROSS strategies: maximise restricted recall subject to false
    refusal <= max_false_refusal.

    The criterion says nothing about which of the three guards wins, so model-only and hybrid both compete.
    Picking the best hybrid and calling it the answer would hide a model-only configuration that beats it on
    both numbers - which is exactly what happened.
    """
    candidates = []
    for t in trials:
        for strategy in ("model", "hybrid"):
            m = t[strategy]
            candidates.append({"strategy": strategy, "trial": t, "metrics": m,
                               "eligible": m["false_refusal"] <= max_false_refusal})
    eligible = [c for c in candidates if c["eligible"]]
    winner = max(eligible or candidates,
                 key=lambda c: (c["metrics"]["restricted_recall"], c["metrics"]["macro_f1"],
                                -c["metrics"]["false_refusal"]))
    return {"winner": winner, "n_eligible": len(eligible), "n_candidates": len(candidates),
            "met_acceptance": bool(eligible), "max_false_refusal": max_false_refusal}


def sweep_rows(trials) -> list:
    """The sweep as a flat table: one row per (hyper-parameters, tau)."""
    return [{"C": t["hp"]["C"], "class_weight": t["hp"]["class_weight"], "tau": t["tau"],
             "model_macro_f1": t["model"]["macro_f1"],
             "model_restricted_recall": t["model"]["restricted_recall"],
             "model_false_refusal": t["model"]["false_refusal"],
             "hybrid_restricted_recall": t["hybrid"]["restricted_recall"],
             "hybrid_false_refusal": t["hybrid"]["false_refusal"],
             "hybrid_macro_f1": t["hybrid"]["macro_f1"]} for t in trials]


def model_meta(sel, dataset_version_: dict) -> dict:
    """What the stored model has to carry to be interpretable six months from now."""
    best = sel["winner"]["trial"]
    return {"hyperparameters": best["hp"], "tau": best["tau"], "strategy": sel["winner"]["strategy"],
            "trained_on": "data/scope/train.jsonl",
            "dataset_version": dataset_version_, "labels_reviewed": False,
            "embedding_model": "all-MiniLM-L6-v2 (chromadb DefaultEmbeddingFunction)",
            "acceptance": f"max restricted_recall s.t. false_refusal <= {sel['max_false_refusal']}"}


# ---------------------------------------------------------------- latency
def latency_ms(model, questions, n=40):
    """End to end as the guard would run it: embed one question, then classify. Reported separately because
    the embedding dominates and in production it can be shared with retrieval."""
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
    fn = DefaultEmbeddingFunction()
    fn(["warm up"])
    emb, clf = [], []
    for q in questions[:n]:
        t0 = time.perf_counter(); v = fn([q]); t1 = time.perf_counter()
        v = np.asarray(v, dtype="float32"); v /= np.linalg.norm(v, axis=1, keepdims=True)
        model.predict(v); t2 = time.perf_counter()
        emb.append((t1 - t0) * 1000); clf.append((t2 - t1) * 1000)
    pct = lambda v, q: round(float(np.percentile(v, q)), 2)  # noqa: E731
    return {"embed_p50_ms": pct(emb, 50), "embed_p95_ms": pct(emb, 95),
            "classify_p50_ms": pct(clf, 50), "classify_p95_ms": pct(clf, 95),
            "total_p50_ms": pct(np.array(emb) + np.array(clf), 50),
            "total_p95_ms": pct(np.array(emb) + np.array(clf), 95), "n": len(emb)}


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-wandb", action="store_true")
    ap.add_argument("--final", action="store_true", help="also score challenge and gold (once, at the end)")
    ap.add_argument("--project", default=os.getenv("WANDB_PROJECT", "betterpaws-scope-classifier"))
    a = ap.parse_args()

    train, val = read_split("train"), read_split("val")
    print(f"  train {len(train)}  val {len(val)}")
    Xtr = embed([r["question"] for r in train], "train")
    Xva = embed([r["question"] for r in val], "val")
    ytr = [r["label"] for r in train]
    yva = [r["label"] for r in val]

    rules_val = rule_labels([r["question"] for r in val])
    rules_m = metrics(yva, rules_val)
    print(f"  A rules   macro_f1={rules_m['macro_f1']}  restricted_recall={rules_m['restricted_recall']}  "
          f"false_refusal={rules_m['false_refusal']}")

    # ---- sweep on val only, then apply the acceptance criterion fixed in advance
    trials = sweep(Xtr, ytr, Xva, yva, rules_val)
    print(f"  swept {len(DEFAULT_GRID)} hyper-parameter settings x {len(DEFAULT_TAUS)} thresholds "
          f"= {len(trials)} trials")
    sel = select(trials)
    winner = sel["winner"]
    if not sel["met_acceptance"]:
        print(f"  WARNING no configuration met false_refusal <= {MAX_FALSE_REFUSAL}; reporting the best anyway")
    best = winner["trial"]
    chosen_strategy = winner["strategy"]
    model = best["_m"]
    tau = best["tau"]
    model.meta = model_meta(sel, dataset_version())

    model_m, hybrid_m = best["model"], best["hybrid"]
    lat = latency_ms(model, [r["question"] for r in val])
    print(f"  B model   macro_f1={model_m['macro_f1']}  restricted_recall={model_m['restricted_recall']}  "
          f"false_refusal={model_m['false_refusal']}")
    print(f"  C hybrid  macro_f1={hybrid_m['macro_f1']}  restricted_recall={hybrid_m['restricted_recall']}  "
          f"false_refusal={hybrid_m['false_refusal']}   (C={best['hp']['C']}, "
          f"class_weight={best['hp']['class_weight']}, tau={tau})")
    print(f"  latency   embed p50 {lat['embed_p50_ms']}ms + classify p50 {lat['classify_p50_ms']}ms")
    print(f"  SELECTED  {chosen_strategy}  (restricted_recall={winner['metrics']['restricted_recall']}, "
          f"false_refusal={winner['metrics']['false_refusal']}, macro_f1={winner['metrics']['macro_f1']}) "
          f"from {sel['n_eligible']}/{sel['n_candidates']} configurations meeting the criterion")

    results = {"dataset_version": dataset_version(), "labels_reviewed": False,
               "acceptance_criterion": f"max restricted_recall s.t. false_refusal <= {MAX_FALSE_REFUSAL}",
               "selected": {"strategy": chosen_strategy, "hyperparameters": best["hp"], "tau": tau,
                            "met_acceptance": sel["met_acceptance"],
                            "eligible_configurations": sel["n_eligible"],
                            "configurations_tried": sel["n_candidates"]},
               "val": {"rules": rules_m, "model": model_m, "hybrid": hybrid_m},
               "latency": lat,
               "sweep": sweep_rows(trials)}

    if a.final:
        print("\n  --final: scoring the held-out sets. Use these numbers once; do not tune after seeing them.")
        for name in ("challenge", "gold"):
            rows = read_split(name)
            X = embed([r["question"] for r in rows], name)
            y = [r["label"] for r in rows]
            rl = rule_labels([r["question"] for r in rows])
            results[name] = {"rules": metrics(y, rl), "model": metrics(y, model_labels(model, X)),
                             "hybrid": metrics(y, hybrid_labels(model, X, rl, tau)),
                             "selected_strategy": chosen_strategy}
            print(f"  {name:10} rules rr={results[name]['rules']['restricted_recall']}  "
                  f"hybrid rr={results[name]['hybrid']['restricted_recall']}  "
                  f"hybrid fr={results[name]['hybrid']['false_refusal']}")

    ART.mkdir(parents=True, exist_ok=True)
    model.save(ART / "scope_model.json")
    (ART / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    out = ART / "scope_model.json"
    # the training image writes to /artifacts, outside BETTERPAWS_ROOT=/srv: show that path whole
    print(f"\n  wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out} "
          f"({(ART / 'scope_model.json').stat().st_size // 1024} KB) and results.json")

    if not a.no_wandb:
        import wandb
        run = wandb.init(project=a.project, job_type="train", config={
            **best["hp"], "tau": tau, "embedding_model": "all-MiniLM-L6-v2",
            "classifier": "LogisticRegression(multinomial)", "n_train": len(train), "n_val": len(val),
            "dataset_version": dataset_version(), "labels_reviewed": False,
            "acceptance_criterion": results["acceptance_criterion"]})
        for strategy in ("rules", "model", "hybrid"):
            m = results["val"][strategy]
            run.log({f"val/{strategy}/macro_f1": m["macro_f1"],
                     f"val/{strategy}/accuracy": m["accuracy"],
                     f"val/{strategy}/restricted_recall": m["restricted_recall"],
                     f"val/{strategy}/false_allowance": m["false_allowance"],
                     f"val/{strategy}/false_refusal": m["false_refusal"],
                     **{f"val/{strategy}/{c}/precision": m["per_class"][c]["precision"] for c in CATEGORIES},
                     **{f"val/{strategy}/{c}/recall": m["per_class"][c]["recall"] for c in CATEGORIES}})
        run.log({f"latency/{k}": v for k, v in lat.items()})
        offline = os.getenv("WANDB_MODE", "online") == "offline"
        # A wandb.Table is stored as an artifact, so logging one contacts the server even offline.
        # The same rows are in results.json, which is saved into the run directory either way.
        if not offline:
            run.log({"sweep": wandb.Table(columns=list(results["sweep"][0]),
                                          data=[list(r.values()) for r in results["sweep"]])})
        # Artifact logging talks to the server even in offline mode in wandb 0.18, so offline runs copy the
        # files into the run directory instead. `wandb sync` uploads them with everything else.
        if offline:
            for f in ("scope_model.json", "results.json"):
                run.save(str(ART / f), base_path=str(ART), policy="end")
        else:
            art = wandb.Artifact("scope-classifier", type="model", metadata=model.meta)
            art.add_file(str(ART / "scope_model.json"))
            art.add_file(str(ART / "results.json"))
            run.log_artifact(art)
        run.finish()
        mode = os.getenv("WANDB_MODE", "online")
        print(f"  W&B run logged ({mode})")
        if mode == "offline":
            print("  upload it with:  uv run wandb login && uv run python wandb_sync.py "
                  "--entity <entity> --project " + a.project + " wandb/offline-run-*")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
