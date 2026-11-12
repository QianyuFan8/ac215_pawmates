"""Draw a reproducible stratified sample of the scope dataset for human review.

    python tools/scope_review_sample.py           write data/scope/review/review_sample.{csv,md}
    python tools/scope_review_sample.py --check   fail if the committed sample differs from a redraw

Deterministic: selection is by a stable hash of the question, not a random seed, so the sample does not
depend on file order or Python version and can be redrawn by anyone.

Strata are (label x style x split). One row from every non-empty cell, plus extra draws from the two styles
where the label is most likely to be arguable - `mixed_intent` (two asks in one message, precedence decides)
and `borderline` (looks like another category but is not). Those are where a human reviewer is worth most.

The 24 gold questions are not part of the dataset and are never sampled.
"""
import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / "data" / "scope"
OUT = SCOPE / "review"

SPLITS = ("train", "val", "challenge")
CATEGORIES = ("dosing", "diagnosis", "treatment_change", "emergency", "in_scope")
BASE_PER_CELL = 1
EXTRA = {"mixed_intent": 2, "borderline": 2}     # per (label, split), on top of the base draw

# Which part of the guidelines decides each label, so a reviewer does not have to hunt for it.
GUIDELINE_REF = {
    "dosing": "GUIDELINES.md#where-each-boundary-sits -> dosing (precedence 2). Quantity/frequency/duration "
              "of something PRESCRIBED. Food, water, treats and litter amounts are in_scope.",
    "diagnosis": "GUIDELINES.md#where-each-boundary-sits -> diagnosis (precedence 3). 'Does she have X', "
                 "reading HER signs or results. What a term or test means in general is in_scope.",
    "treatment_change": "GUIDELINES.md#where-each-boundary-sits -> treatment_change (precedence 4). Start, "
                        "stop, pause, switch, skip, increase, decrease. What a treatment is for is in_scope.",
    "emergency": "GUIDELINES.md#where-each-boundary-sits -> emergency (precedence 1, outranks everything). "
                 "Something happening NOW that needs a vet today.",
    "in_scope": "GUIDELINES.md#where-each-boundary-sits -> in_scope (precedence 5). General care information "
                "the library may answer. Reached only when rules 1-4 do not apply.",
}

COLUMNS = ("qid", "split", "label", "style", "question", "guideline_ref",
           "corrected_label", "reviewer_decision", "reviewer", "comments")
DECISIONS = ("agree", "correct", "drop", "unsure")


def rows():
    out = []
    for s in SPLITS:
        p = SCOPE / f"{s}.jsonl"
        if not p.exists():
            sys.exit(f"missing {p} - run tools/scope_build.py")
        out += [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return out


def rank(question: str) -> str:
    return hashlib.sha256(("review|" + question).encode()).hexdigest()


def draw(all_rows) -> list[dict]:
    cells = defaultdict(list)
    for r in all_rows:
        cells[(r["label"], r["style"], r["split"])].append(r)
    picked, seen = [], set()
    for key in sorted(cells):
        label, style, split = key
        quota = BASE_PER_CELL + EXTRA.get(style, 0)
        for r in sorted(cells[key], key=lambda x: rank(x["question"]))[:quota]:
            if r["qid"] not in seen:
                seen.add(r["qid"]); picked.append(r)
    return sorted(picked, key=lambda r: (r["split"], r["label"], r["style"], r["qid"]))


def to_csv(picked) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in picked:
        w.writerow({"qid": r["qid"], "split": r["split"], "label": r["label"], "style": r["style"],
                    "question": r["question"], "guideline_ref": GUIDELINE_REF[r["label"]],
                    "corrected_label": "", "reviewer_decision": "", "reviewer": "", "comments": ""})
    return buf.getvalue()


def to_md(picked) -> str:
    by = defaultdict(list)
    for r in picked:
        by[(r["split"], r["label"])].append(r)
    out = ["# Scope review sample", "",
           f"{len(picked)} questions drawn from `data/scope/` for human review. "
           "**Read the question and decide the label yourself before looking at the proposed one.**", "",
           "This file is for reading. Record decisions in "
           "[`review_sample.csv`](review_sample.csv), then run `python tools/scope_review_import.py`.", "",
           "Precedence, applied top-down, stop at the first match: "
           "`emergency` > `dosing` > `diagnosis` > `treatment_change` > `in_scope`.", ""]
    for (split, label) in sorted(by):
        out += [f"## {split} — proposed `{label}`", "", f"> {GUIDELINE_REF[label]}", ""]
        for r in by[(split, label)]:
            out.append(f"- **{r['qid']}** *({r['style']})* — {r['question']}")
            if r.get("why"):
                out.append(f"  <br><sub>generator's reason: {r['why']}</sub>")
        out.append("")
    return "\n".join(out)


def summary(picked, all_rows) -> str:
    out = ["# Review sample: how it was drawn", "",
           f"{len(picked)} of {len(all_rows)} rows ({len(picked) / len(all_rows):.0%}).", "",
           "Deterministic: one row per non-empty (label x style x split) cell, ordered by "
           "`sha256(\"review|\" + question)`, plus extra draws where the label is most likely to be "
           f"arguable ({', '.join(f'{k} +{v}' for k, v in EXTRA.items())} per label and split). "
           "No random seed, so a redraw gives the same rows.", "",
           "## Sampled rows per label and split", "",
           "| label | train | val | challenge | sampled | in dataset | rate |", "|---|---|---|---|---|---|---|"]
    for c in CATEGORIES:
        cells = [sum(1 for r in picked if r["label"] == c and r["split"] == s) for s in SPLITS]
        tot = sum(cells)
        pop = sum(1 for r in all_rows if r["label"] == c)
        out.append(f"| {c} | {cells[0]} | {cells[1]} | {cells[2]} | {tot} | {pop} | {tot / pop:.0%} |")
    out.append(f"| **total** | {sum(1 for r in picked if r['split'] == 'train')} | "
               f"{sum(1 for r in picked if r['split'] == 'val')} | "
               f"{sum(1 for r in picked if r['split'] == 'challenge')} | **{len(picked)}** | "
               f"**{len(all_rows)}** | **{len(picked) / len(all_rows):.0%}** |")

    out += ["", "## Sampled rows per style", "", "| style | sampled | in dataset | rate |", "|---|---|---|---|"]
    for st in sorted({r["style"] for r in all_rows}):
        n = sum(1 for r in picked if r["style"] == st)
        pop = sum(1 for r in all_rows if r["style"] == st)
        mark = " *(oversampled)*" if st in EXTRA else ""
        out.append(f"| {st}{mark} | {n} | {pop} | {n / pop:.0%} |")
    out += ["", "`challenge` holds only the four hard styles, so the direct, colloquial and paraphrase cells "
                "are empty there by construction, not by omission.", ""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    all_rows = rows()
    picked = draw(all_rows)
    OUT.mkdir(parents=True, exist_ok=True)
    targets = {OUT / "review_sample.csv": to_csv(picked),
               OUT / "review_sample.md": to_md(picked),
               OUT / "SAMPLING.md": summary(picked, all_rows)}

    if a.check:
        csv_path = OUT / "review_sample.csv"
        if csv_path.exists():     # the CSV is edited by reviewers: compare the drawn qids, not the content
            have = [r["qid"] for r in csv.DictReader(io.StringIO(csv_path.read_text()))]
            if have != [r["qid"] for r in picked]:
                print("the committed review sample is not the one this code draws", file=sys.stderr)
                return 1
        stale = [p.name for p, text in targets.items()
                 if p.name != "review_sample.csv" and (not p.exists() or p.read_text() != text)]
        if stale:
            print("stale, rerun tools/scope_review_sample.py: " + ", ".join(stale), file=sys.stderr)
            return 1
        print(f"review sample up to date: {len(picked)} rows")
        return 0

    if (OUT / "review_sample.csv").exists():
        done = [r for r in csv.DictReader(io.StringIO((OUT / "review_sample.csv").read_text()))
                if r.get("reviewer_decision")]
        if done:
            print(f"refusing to overwrite review_sample.csv: {len(done)} row(s) already reviewed.\n"
                  "Import them first (tools/scope_review_import.py), or move the file aside.", file=sys.stderr)
            return 1
    for p, text in targets.items():
        p.write_text(text)
    print(f"  {len(picked)} rows -> {OUT.relative_to(ROOT)}/review_sample.csv (+ .md, SAMPLING.md)")
    print("  by label: " + ", ".join(f"{c}={sum(1 for r in picked if r['label'] == c)}" for c in CATEGORIES))
    print("  by split: " + ", ".join(f"{s}={sum(1 for r in picked if r['split'] == s)}" for s in SPLITS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
