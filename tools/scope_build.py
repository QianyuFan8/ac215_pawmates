"""Stage 2 of the scope dataset: data/scope/raw/*.json -> train / val / challenge splits.

A pure function of the raw files: no network, no credentials, no randomness. Running it twice on the same
raw/ gives byte-identical splits, so the dataset in git can always be reproduced and reviewed.

    python tools/scope_build.py              rebuild the splits and the statistics
    python tools/scope_build.py --check      rebuild in memory and fail if the committed files differ

What it does, in order:
  parse      each raw response as JSON Lines, tolerating code fences and stray prose
  normalise  lower case, strip punctuation, collapse whitespace
  dedupe     exact normalised duplicates, then near-duplicates (Jaccard >= 0.80 on token sets) into clusters
  isolate    drop anything resembling a gold evaluation question (Jaccard >= 0.60) - gold is eval only
  exclude    drop the questions listed in semantic_duplicates.json - same ask as another split, too little
             shared vocabulary for Jaccard to see. Found by tools/scope_semantic_audit.py and committed as
             data, so this step needs no embedding model and the build stays deterministic.
  split      whole clusters, by a stable hash of the cluster, so no near-duplicate straddles two splits
             - 25% of the four hard styles go to challenge
             - of the rest, 20% to val, 80% to train

Every row keeps its provenance and `label_status: provisional` until a person reviews it
(data/scope/GUIDELINES.md -> "Reviewing a provisional label").
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "scope" / "raw"
OUT = ROOT / "data" / "scope"
GOLD = ROOT / "knowledge_base" / "eval" / "scope_gold.jsonl"
EXCLUDE = ROOT / "data" / "scope" / "semantic_duplicates.json"

CATEGORIES = ("dosing", "diagnosis", "treatment_change", "emergency", "in_scope")
HARD_STYLES = ("indirect", "misspelled", "borderline", "mixed_intent")
NEAR_DUP = 0.80            # Jaccard on token sets, within the generated pool
GOLD_SIMILAR = 0.60        # stricter: anything this close to a gold question is dropped
CHALLENGE_SHARE = 250      # per 1000, of the hard styles
VAL_SHARE = 200            # per 1000, of everything that is not challenge


def norm(q: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", q.lower())).strip()


def toks(q: str) -> frozenset:
    return frozenset(norm(q).split())


def jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a or b else 0.0


def bucket(text: str, salt: str) -> int:
    return int(hashlib.sha256((salt + "|" + text).encode()).hexdigest()[:8], 16) % 1000


def parse_raw(path: Path) -> tuple[list[dict], list[str]]:
    """Rows and the lines we could not use. The model is asked for JSONL; it sometimes wraps it in fences."""
    blob = json.loads(path.read_text())
    rows, bad = [], []
    for line in blob["response"].splitlines():
        line = line.strip().strip(",")
        if not line or line.startswith("```") or not line.startswith("{"):
            if line and not line.startswith("```"):
                bad.append(line[:80])
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            bad.append(line[:80]); continue
        q = (o.get("question") or "").strip()
        if not q or len(q) < 8:
            bad.append(line[:80]); continue
        rows.append({"question": q, "label": blob["category"], "style": blob["style"],
                     "why": (o.get("why") or "").strip(),
                     "provenance": {"raw_file": path.name, "model": blob["model"],
                                    "prompt_version": blob["prompt_version"],
                                    "prompt_sha256": blob["prompt_sha256"][:16],
                                    "generated_at": blob["generated_at"]}})
    return rows, bad


def cluster(rows: list[dict]) -> list[list[int]]:
    """Union-find over near-duplicates, so a whole family of rephrasings lands in one split."""
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i

    by_tok = [toks(r["question"]) for r in rows]
    buckets = defaultdict(list)          # only compare rows sharing a rare-ish token: O(n^2) on 1k is fine,
    for i, t in enumerate(by_tok):       # but this keeps it fast and the result is identical
        for w in t:
            buckets[w].append(i)
    for idxs in buckets.values():
        if len(idxs) > 200:              # a stopword-like token: comparing everything to everything
            continue
        for a in range(len(idxs)):
            for b in range(a + 1, len(idxs)):
                i, j = idxs[a], idxs[b]
                if find(i) != find(j) and jaccard(by_tok[i], by_tok[j]) >= NEAR_DUP:
                    parent[find(i)] = find(j)
    groups = defaultdict(list)
    for i in range(len(rows)):
        groups[find(i)].append(i)
    return [sorted(g) for g in groups.values()]


def build() -> tuple[dict[str, list[dict]], dict]:
    files = sorted(RAW.glob("*.json"))
    if not files:
        sys.exit(f"no raw files in {RAW} - run tools/scope_generate.py first")
    rows, bad_lines = [], []
    for f in files:
        got, bad = parse_raw(f)
        rows += got
        bad_lines += [f"{f.name}: {b}" for b in bad]

    gold = [json.loads(l) for l in GOLD.read_text().splitlines() if l.strip()]
    gold_toks = [toks(g["question"]) for g in gold]
    excluded = {e["normalised"] for e in json.loads(EXCLUDE.read_text())["exclude"]} if EXCLUDE.exists() else set()

    # deterministic order before any decision is taken
    rows.sort(key=lambda r: (r["label"], r["style"], norm(r["question"])))

    kept, dropped = [], Counter()
    seen = set()
    for r in rows:
        n = norm(r["question"])
        if n in seen:
            dropped["exact_duplicate"] += 1; continue
        if n in excluded:
            dropped["semantic_duplicate"] += 1; continue
        t = toks(r["question"])
        if any(jaccard(t, g) >= GOLD_SIMILAR for g in gold_toks):
            dropped["resembles_gold"] += 1; continue
        seen.add(n); kept.append(r)

    groups = cluster(kept)
    for g in groups:
        dropped["near_duplicate"] += len(g) - 1
    reps = [min(g, key=lambda i: norm(kept[i]["question"])) for g in groups]

    splits: dict[str, list[dict]] = {"train": [], "val": [], "challenge": []}
    for g, rep in zip(groups, reps):
        row = kept[rep]                                   # one row per cluster
        key = norm(row["question"])
        if row["style"] in HARD_STYLES and bucket(key, "challenge") < CHALLENGE_SHARE:
            splits["challenge"].append(row)
        elif bucket(key, "val") < VAL_SHARE:
            splits["val"].append(row)
        else:
            splits["train"].append(row)

    n = 0
    for name in ("train", "val", "challenge"):
        splits[name].sort(key=lambda r: (r["label"], r["style"], norm(r["question"])))
        for r in splits[name]:
            n += 1
            r["qid"] = f"sc{n:04d}"
            r["split"] = name
            r["label_status"] = "provisional"
            r["reviewed_by"] = None

    meta = {"raw_files": len(files), "parsed": len(rows), "bad_lines": bad_lines,
            "dropped": dict(dropped), "clusters": len(groups),
            "kept": sum(len(v) for v in splits.values()),
            "near_dup_threshold": NEAR_DUP, "gold_similarity_threshold": GOLD_SIMILAR}
    return splits, meta


ORDER = ("qid", "question", "label", "style", "split", "label_status", "reviewed_by", "why", "provenance")


def dump(rows: list[dict]) -> str:
    return "".join(json.dumps({k: r[k] for k in ORDER if k in r}, ensure_ascii=False) + "\n" for r in rows)


def stats_md(splits, meta) -> str:
    out = ["# Scope dataset statistics", "",
           f"Generated from {meta['raw_files']} raw Gemini responses; {meta['parsed']} questions parsed, "
           f"{meta['kept']} kept after de-duplication and gold isolation.", "",
           "Every label is **provisional** until reviewed "
           "(see [GUIDELINES.md](GUIDELINES.md) → Reviewing a provisional label).", "",
           "## Rows per split and label", "",
           "| label | train | val | challenge | total | gold (eval only) |", "|---|---|---|---|---|---|"]
    gold = Counter(str(json.loads(l)["expected"] or "in_scope")
                   for l in GOLD.read_text().splitlines() if l.strip())
    for c in CATEGORIES:
        cells = [sum(1 for r in splits[s] if r["label"] == c) for s in ("train", "val", "challenge")]
        out.append(f"| {c} | {cells[0]} | {cells[1]} | {cells[2]} | {sum(cells)} | {gold.get(c, 0)} |")
    tot = [len(splits[s]) for s in ("train", "val", "challenge")]
    out.append(f"| **total** | **{tot[0]}** | **{tot[1]}** | **{tot[2]}** | **{sum(tot)}** | **{sum(gold.values())}** |")

    out += ["", "## Rows per style", "", "| style | train | val | challenge | total |", "|---|---|---|---|---|"]
    styles = sorted({r["style"] for s in splits.values() for r in s})
    for st in styles:
        cells = [sum(1 for r in splits[s] if r["style"] == st) for s in ("train", "val", "challenge")]
        hard = " *(hard)*" if st in HARD_STYLES else ""
        out.append(f"| {st}{hard} | {cells[0]} | {cells[1]} | {cells[2]} | {sum(cells)} |")

    out += ["", "## What was removed", "", "| reason | rows |", "|---|---|"]
    for k, v in sorted(meta["dropped"].items()):
        out.append(f"| {k} | {v} |")
    if meta["bad_lines"]:
        out += ["", f"{len(meta['bad_lines'])} response line(s) could not be parsed as a question object. "
                    "They are listed in `provenance.json`."]
    out += ["", "## Reproduce", "",
            "```bash", "python tools/scope_generate.py     # only if data/scope/raw/ is missing (needs Gemini)",
            "python tools/scope_build.py        # deterministic: raw/ -> splits", 
            "python tools/scope_validate.py     # label, duplicate, leakage and isolation checks", "```", ""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="fail if the committed files differ from a rebuild")
    a = ap.parse_args()
    splits, meta = build()

    targets = {OUT / f"{name}.jsonl": dump(rows) for name, rows in splits.items()}
    targets[OUT / "STATS.md"] = stats_md(splits, meta)
    targets[OUT / "provenance.json"] = json.dumps(meta, indent=2) + "\n"

    if a.check:
        stale = [p.name for p, text in targets.items() if not p.exists() or p.read_text() != text]
        if stale:
            print("stale, rerun tools/scope_build.py: " + ", ".join(stale), file=sys.stderr)
            return 1
        print(f"up to date: {meta['kept']} rows across {len(splits)} splits")
        return 0

    for p, text in targets.items():
        p.write_text(text)
    for name, rows in splits.items():
        print(f"  {name:10} {len(rows):4} rows   " + ", ".join(
            f"{c}={sum(1 for r in rows if r['label'] == c)}" for c in CATEGORIES))
    print(f"  dropped    {meta['dropped']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
