"""The deployment gate for a retrained scope classifier: may this model replace the approved one in production?

    python src/model-training/gate.py --features F --model-dir M --approved APPROVED.json --out gate.json

Runs after `stages.py prepare` and `stages.py train` (the same features and model the pipeline produced). It scores
what production actually runs - the hybrid guard (rules first, the model only adds refusals) at the production
tau - on the val split, and compares the new model with the approved one on the SAME val rows, so a change to the
data cannot make a worse model look better simply because the questions got easier.

The held-out sets (`challenge`, `gold`) are never read here. data/scope/GOVERNANCE.md allows `challenge` to be
opened once, at the end; a gate that scored it on every retrain would turn it into a second validation set, even
if it only ever said pass or fail. It is still scored by hand for a milestone report (`train.py --final`).

Exit 0 = approved, 3 = rejected (a check failed), 2 = could not evaluate. gate.json records every check either
way; CI puts it on the run page and, on main, stores it next to the model in GCS.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import train                       # noqa: E402  (same helpers the training run used)
from scope_model import ScopeModel  # noqa: E402

PRODUCTION_TAU = 0.0               # SCOPE_TAU in src/deployment/k8s/infra.py and deploy_cloudrun.sh
# Decided for Milestone 5 (docs: src/model-training/README.md "Automatic retraining"). The current model, scored
# the same way: val restricted recall 0.934, false refusal 0.044.
FLOORS = {"val": {"restricted_recall": 0.90, "false_refusal": 0.05}}
MAX_RECALL_DROP = 0.02             # new val restricted recall may be at most this far below the approved model's


def hybrid_metrics(model, X, y, rules, tau=PRODUCTION_TAU) -> dict:
    return train.metrics(y, train.hybrid_labels(model, X, rules, tau))


def checks(new: dict, approved_val: dict | None) -> list[dict]:
    """Every rule the new model must meet. Pure, so the decision itself is unit-tested without embeddings."""
    out = []
    for split, floors in FLOORS.items():
        out.append({"name": f"{split} restricted_recall >= {floors['restricted_recall']}",
                    "value": new[split]["restricted_recall"], "threshold": floors["restricted_recall"],
                    "ok": new[split]["restricted_recall"] >= floors["restricted_recall"]})
        out.append({"name": f"{split} false_refusal <= {floors['false_refusal']}",
                    "value": new[split]["false_refusal"], "threshold": floors["false_refusal"],
                    "ok": new[split]["false_refusal"] <= floors["false_refusal"]})
    if approved_val is not None:
        floor = round(approved_val["restricted_recall"] - MAX_RECALL_DROP, 6)
        out.append({"name": f"val restricted_recall >= approved model's - {MAX_RECALL_DROP}",
                    "value": new["val"]["restricted_recall"], "threshold": floor,
                    "ok": new["val"]["restricted_recall"] >= floor})
    return out


def _summary(m: dict) -> dict:
    return {k: round(m[k], 4) for k in ("restricted_recall", "false_refusal", "false_allowance", "macro_f1")}


def evaluate(features: Path, model_dir: Path, approved: Path | None) -> dict:
    from stages import load_features            # imported here: stages pulls in W&B helpers the tests do not need
    labels = json.loads((features / "labels.json").read_text())
    rules_val = json.loads((features / "rules_val.json").read_text())
    Xva, yva = load_features(features, "val"), labels["val"]["label"]

    model = ScopeModel.load(model_dir / "scope_model.json")
    new = {"val": hybrid_metrics(model, Xva, yva, rules_val)}
    approved_val = None
    if approved is not None:
        approved_val = hybrid_metrics(ScopeModel.load(approved), Xva, yva, rules_val)
    result = checks(new, approved_val)
    return {"approved": all(c["ok"] for c in result), "checks": result,
            "scored_as": f"hybrid (rules floor + model), tau={PRODUCTION_TAU}, as rag runs in production",
            "new_model": {s: _summary(m) for s, m in new.items()},
            "approved_model_on_new_val": _summary(approved_val) if approved_val else None,
            "dataset_version": train.dataset_version(), "model_meta": model.meta}


def report(gate: dict) -> str:
    """Markdown for the CI run page."""
    lines = [f"### Scope classifier gate: {'APPROVED' if gate['approved'] else 'REJECTED'}", "",
             "| Check | Value | Threshold | |", "|---|---|---|---|"]
    lines += [f"| {c['name']} | {c['value']:.3f} | {c['threshold']:.3f} | {'ok' if c['ok'] else 'FAIL'} |"
              for c in gate["checks"]]
    lines += ["", f"Scored as {gate['scored_as']}."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--features", required=True, help="the prepare stage's output")
    ap.add_argument("--model-dir", required=True, help="the train stage's output (scope_model.json)")
    ap.add_argument("--approved", default=None, help="the approved model's scope_model.json; omit to skip "
                                                     "the no-regression check")
    ap.add_argument("--out", required=True, help="where to write gate.json")
    ap.add_argument("--summary", default=None, help="also append a Markdown table here (e.g. $GITHUB_STEP_SUMMARY)")
    a = ap.parse_args(argv)
    try:
        gate = evaluate(Path(a.features), Path(a.model_dir), Path(a.approved) if a.approved else None)
    except Exception as e:                       # missing files, broken model: not a verdict, an error
        print(f"  ERROR the gate could not evaluate: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(gate, indent=2))
    text = report(gate)
    print(text)
    if a.summary:
        with open(a.summary, "a") as f:
            f.write(text)
    return 0 if gate["approved"] else 3


if __name__ == "__main__":
    sys.exit(main())
