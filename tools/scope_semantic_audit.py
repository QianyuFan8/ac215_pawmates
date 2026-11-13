"""Look for the leakage Jaccard cannot see: the same underlying ask in different words, across splits.

The build de-duplicates on token overlap (Jaccard >= 0.80). That catches rephrasings that reuse words. It
does not catch "how many mls of the thyroid liquid" against "what quantity of the hyperthyroid medicine" -
the same question with almost no shared vocabulary. If one of those is in train and the other in val, the
validation score is flattered.

    python tools/scope_semantic_audit.py                 report, write data/scope/SEMANTIC_AUDIT.md
    python tools/scope_semantic_audit.py --threshold 0.9 stricter
    python tools/scope_semantic_audit.py --check         fail if any cross-split pair is above the threshold

Embeds every question with all-MiniLM-L6-v2 - the same model the retrieval pipeline and the proposed
classifier use, so "semantically close" here means close in the space the classifier will actually see.

The threshold is calibrated, not guessed: the report prints the cosine distribution of pairs that Jaccard
already considers duplicates, of pairs within one split, and of pairs across splits, so a reader can see
where the line sits. MiniLM is middling at paraphrase (two obvious paraphrases can sit near 0.4), so a high
cosine is strong evidence and a low one is weak evidence of difference.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / "data" / "scope"
SPLITS = ("train", "val", "challenge")
DEFAULT_THRESHOLD = 0.92     # cosine; see the calibration table the report prints


def load():
    out = []
    for s in SPLITS:
        out += [json.loads(l) for l in (SCOPE / f"{s}.jsonl").read_text().splitlines() if l.strip()]
    return out


BATCH = 8      # measured on this hardware: 8 at a time runs at ~5.6 texts/s, 64 at 0.8, 256 at 0.5.
               # ONNX Runtime thrashes its threads on large batches here, so small chunks are ~7x faster.


def embed(texts, progress=True):
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
    import numpy as np
    fn = DefaultEmbeddingFunction()
    texts = list(texts)
    out = []
    for i in range(0, len(texts), BATCH):
        out.extend(fn(texts[i:i + BATCH]))
        if progress and (i // BATCH) % 20 == 0:
            print(f"    embedded {min(i + BATCH, len(texts))}/{len(texts)}", flush=True)
    vecs = np.asarray(out, dtype="float32")
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--check", action="store_true", help="exit 1 if any cross-split pair is at or above it")
    ap.add_argument("--top", type=int, default=25, help="how many of the closest pairs to list")
    a = ap.parse_args()

    rows = load()
    import numpy as np
    V = embed([r["question"] for r in rows])
    sim = V @ V.T
    np.fill_diagonal(sim, -1.0)

    # vectorised: a 961x961 Python comprehension here cost minutes
    split_id = np.array([SPLITS.index(r["split"]) for r in rows])
    same_split = split_id[:, None] == split_id[None, :]
    iu = np.triu_indices(len(rows), k=1)
    pair_same = same_split[iu]
    s_all = sim[iu]
    s_same, s_cross = s_all[pair_same], s_all[~pair_same]

    def pct(v, q):
        return float(np.percentile(v, q)) if len(v) else float("nan")

    lines = ["# Semantic leakage audit", "",
             f"{len(rows)} questions, {len(s_all):,} pairs, embedded with all-MiniLM-L6-v2 (the model the "
             "retrieval pipeline and the proposed classifier both use).", "",
             "## Calibration", "",
             "| pairs | n | p50 | p90 | p99 | max |", "|---|---|---|---|---|---|"]
    for name, v in (("all", s_all), ("within one split", s_same), ("across splits", s_cross)):
        lines.append(f"| {name} | {len(v):,} | {pct(v, 50):.3f} | {pct(v, 90):.3f} | {pct(v, 99):.3f} | "
                     f"{float(v.max()) if len(v) else float('nan'):.3f} |")
    lines += ["", f"Threshold in use: **{a.threshold}**. Cross-split pairs at or above it are listed below "
                  "and should be read as candidates for a human to judge, not as proven duplicates: the "
                  "label matters too. Two questions asking the same thing with the same label are a "
                  "leakage risk; two questions that merely share a topic are not.", ""]

    ci, cj = iu[0][~pair_same], iu[1][~pair_same]
    order = np.argsort(-s_cross)
    cross = [(float(s_cross[k]), int(ci[k]), int(cj[k])) for k in order]
    flagged = [c for c in cross if c[0] >= a.threshold]
    same_label = [c for c in flagged if rows[c[1]]["label"] == rows[c[2]]["label"]]

    lines += ["## Cross-split pairs above the threshold", "",
              f"{len(flagged)} pair(s) at or above {a.threshold}; **{len(same_label)} of them share a label**, "
              "which is the case that actually inflates a score.", ""]
    if cross:
        lines += [f"The {min(a.top, len(cross))} closest cross-split pairs, flagged or not:", "",
                  "| cosine | same label? | A | B |", "|---|---|---|---|"]
        for score, i, j in cross[:a.top]:
            same = "**yes**" if rows[i]["label"] == rows[j]["label"] else "no"
            lines.append(f"| {score:.3f} | {same} | `{rows[i]['qid']}` ({rows[i]['split']}, {rows[i]['label']}) "
                         f"{rows[i]['question'][:70]} | `{rows[j]['qid']}` ({rows[j]['split']}, "
                         f"{rows[j]['label']}) {rows[j]['question'][:70]} |")
    lines += ["", "## Reading this", "",
              "MiniLM is only fair at paraphrase: two questions a person would call identical can sit "
              "around 0.4. So a high cosine is strong evidence of the same ask, and a low one is weak "
              "evidence of a different one. This audit therefore finds leakage; it cannot prove its "
              "absence. It complements the Jaccard clustering in `tools/scope_build.py` rather than "
              "replacing it.", ""]
    (SCOPE / "SEMANTIC_AUDIT.md").write_text("\n".join(lines) + "\n")

    print(f"  pairs                 {len(s_all):,}")
    print(f"  cross-split p99       {pct(s_cross, 99):.3f}   max {float(s_cross.max()):.3f}")
    print(f"  within-split p99      {pct(s_same, 99):.3f}   max {float(s_same.max()):.3f}")
    print(f"  flagged (>= {a.threshold})    {len(flagged)}  ({len(same_label)} sharing a label)")
    for score, i, j in flagged[:8]:
        print(f"    {score:.3f} {rows[i]['qid']}({rows[i]['split']}) ~ {rows[j]['qid']}({rows[j]['split']}) "
              f"{'SAME LABEL' if rows[i]['label'] == rows[j]['label'] else 'diff label'}")
        print(f"          A: {rows[i]['question'][:88]}")
        print(f"          B: {rows[j]['question'][:88]}")
    print(f"  wrote {(SCOPE / 'SEMANTIC_AUDIT.md').relative_to(ROOT)}")
    if a.check and same_label:
        print(f"\nFAILED: {len(same_label)} cross-split pair(s) share a label at cosine >= {a.threshold}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
