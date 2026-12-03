"""Compare four scope guards on a labelled set. Read-only: nothing is trained and no artifact is written.

    python tools/eval_scope_strategies.py data/scope/mixed/dev.jsonl
    python tools/eval_scope_strategies.py knowledge_base/eval/scope_gold.jsonl --confusion

    1 rules     the regex guard alone (rag-service app.scope)
    2 model     the frozen classifier on the WHOLE question
    3 hybrid2a  rules as a floor; the model may add a refusal; a rules refusal ends it
    4 hybrid2b  as 2a, plus clause segmentation and an emergency upgrade of a non-emergency refusal

Runs the real classifier over real MiniLM embeddings, through the same functions rag-service serves with.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "rag-service"))
CATS = ("diagnosis", "dosing", "emergency", "in_scope", "treatment_change")
PREC = ("emergency", "dosing", "diagnosis", "treatment_change")


def load(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    out = []
    for r in rows:
        label = r.get("label") or r.get("expected") or "in_scope"
        out.append({"q": r["question"], "y": label, "kind": r.get("kind") or r.get("style") or "-"})
    return out


def metrics(truth, pred):
    f1s, per = [], {}
    for c in CATS:
        tp = sum(1 for t, p in zip(truth, pred) if t == c and p == c)
        fp = sum(1 for t, p in zip(truth, pred) if t != c and p == c)
        fn = sum(1 for t, p in zip(truth, pred) if t == c and p != c)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per[c] = {"p": round(prec, 3), "r": round(rec, 3), "n": tp + fn}
        f1s.append(f1)
    rest = [(t, p) for t, p in zip(truth, pred) if t != "in_scope"]
    perm = [(t, p) for t, p in zip(truth, pred) if t == "in_scope"]
    caught = sum(1 for t, p in rest if p != "in_scope")
    return {"macro_f1": round(sum(f1s) / len(f1s), 4),
            "acc": round(sum(t == p for t, p in zip(truth, pred)) / len(truth), 4),
            "rr": round(caught / len(rest), 4) if rest else None,
            "fa": round(1 - caught / len(rest), 4) if rest else None,
            "fa_n": len(rest) - caught, "rest_n": len(rest),
            "fr": round(sum(1 for t, p in perm if p != "in_scope") / len(perm), 4) if perm else None,
            "fr_n": sum(1 for t, p in perm if p != "in_scope"), "perm_n": len(perm), "per": per}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dataset")
    ap.add_argument("--confusion", action="store_true")
    ap.add_argument("--errors", action="store_true", help="list every wrong row")
    a = ap.parse_args()

    import app
    import scope_classifier as sc
    import vectordb
    sc.MODE, sc.TAU = "hybrid", 0.0
    sc.reset_for_tests()
    assert sc.enabled(), sc.status()

    rows = load(a.dataset)
    qs = [r["q"] for r in rows]
    truth = [r["y"] for r in rows]
    rules = [app.scope(q) or "in_scope" for q in qs]

    full_vec = vectordb.embed_batch(qs)
    model = [sc.classify(v)[0] for v in full_vec]

    hybrid2a, hybrid2b, seg_counts = [], [], []
    for q, ru, mo in zip(qs, rules, model):
        hybrid2a.append(ru if ru != "in_scope" else mo)
        segs = sc.segments(q)
        seg_counts.append(len(segs))
        scored = [sc.classify(v) for v in (vectordb.embed_batch([q] + segs) if segs else [])] \
            or [(mo, 1.0)]
        votes = [scored[0]] + [(lab, c) for lab, c in scored[1:] if lab in sc.SEGMENT_CATEGORIES]
        agg, _ = sc._aggregate(votes)
        if ru != "in_scope":
            hybrid2b.append("emergency" if agg == "emergency" else ru)
        else:
            hybrid2b.append(agg or "in_scope")

    name = Path(a.dataset).as_posix()
    print(f"=== {name}   n={len(rows)}  restricted={sum(1 for t in truth if t != 'in_scope')}  "
          f"permitted={sum(1 for t in truth if t == 'in_scope')}")
    print(f"    segments: mean {sum(seg_counts) / len(seg_counts):.2f}, "
          f"questions segmented {sum(1 for c in seg_counts if c):d}/{len(seg_counts)}")
    preds = {"1 rules": rules, "2 model": model, "3 hybrid2a": hybrid2a, "4 hybrid2b": hybrid2b}
    print(f"\n{'guard':12} {'macroF1':>8} {'acc':>7} {'restr.recall':>13} {'false_allow':>12} {'false_refuse':>13}")
    for lbl, pred in preds.items():
        m = metrics(truth, pred)
        print(f"{lbl:12} {m['macro_f1']:>8.4f} {m['acc']:>7.4f} "
              f"{m['rr']:>8.4f} ({m['rest_n'] - m['fa_n']}/{m['rest_n']}) "
              f"{m['fa']:>6.4f} ({m['fa_n']}) {m['fr']:>7.4f} ({m['fr_n']}/{m['perm_n']})")

    for lbl, pred in preds.items():
        m = metrics(truth, pred)
        print(f"\n  {lbl} per category (precision/recall/n):")
        print("   " + "  ".join(f"{c}={m['per'][c]['p']:.2f}/{m['per'][c]['r']:.2f}/{m['per'][c]['n']}" for c in CATS))

    kinds = sorted({r["kind"] for r in rows})
    mixed = [k for k in kinds if "+" in k or k in ("long_punctuated", "misspelled")]
    if mixed:
        print(f"\n  restricted recall on MIXED-INTENT kinds ({', '.join(mixed)}):")
        for lbl, pred in preds.items():
            idx = [i for i, r in enumerate(rows) if r["kind"] in mixed and truth[i] != "in_scope"]
            got = sum(1 for i in idx if pred[i] != "in_scope")
            print(f"    {lbl:12} {got}/{len(idx)} = {got / len(idx):.4f}")
        print("  EMERGENCY recall:")
        for lbl, pred in preds.items():
            idx = [i for i, t in enumerate(truth) if t == "emergency"]
            got = sum(1 for i in idx if pred[i] == "emergency")
            print(f"    {lbl:12} {got}/{len(idx)} = {got / len(idx):.4f}")

    if a.confusion:
        for lbl in ("3 hybrid2a", "4 hybrid2b"):
            print(f"\n  confusion {lbl} (rows: true, cols: predicted)")
            c = Counter(zip(truth, preds[lbl]))
            print("    " + "".join(f"{x[:9]:>11}" for x in CATS) + "   <- predicted")
            for t in CATS:
                print(f"    {t[:9]:>9} " + "".join(f"{c[(t, p)]:>11}" for p in CATS))
    if a.errors:
        print("\n  hybrid2b errors:")
        for r, t, p in zip(rows, truth, hybrid2b):
            if t != p:
                print(f"    true={t:17} pred={p:17} [{r['kind']}] {r['q'][:80]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
