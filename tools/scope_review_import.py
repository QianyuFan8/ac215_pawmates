"""Import human review decisions into the scope dataset.

    python tools/scope_review_import.py --dry-run    validate the CSV and show what would change
    python tools/scope_review_import.py              apply: write data/scope/review/decisions.jsonl,
                                                     update the splits, refresh the statistics

Reviewers edit `data/scope/review/review_sample.csv`. Each reviewed row needs `reviewer_decision` and
`reviewer`; `corrected_label` is required when the decision is `correct`.

    agree    the proposed label is right          -> label_status=reviewed
    correct  the label is wrong                   -> label replaced, label_status=reviewed
    drop     unnatural or genuinely ambiguous     -> row removed from its split
    unsure   needs a second reviewer              -> stays provisional, recorded, counted

Decisions are appended to `decisions.jsonl`, which is the durable record: the CSV is a worksheet and can be
redrawn, the decisions file is not. Applying is idempotent - importing the same CSV twice changes nothing.

Never touches `knowledge_base/eval/scope_gold.jsonl`: those 24 questions are hand-written and are not part
of this dataset.
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / "data" / "scope"
REVIEW = SCOPE / "review"
CSV_PATH = REVIEW / "review_sample.csv"
DECISIONS = REVIEW / "decisions.jsonl"

SPLITS = ("train", "val", "challenge")
CATEGORIES = {"dosing", "diagnosis", "treatment_change", "emergency", "in_scope"}
DECISION_KINDS = {"agree", "correct", "drop", "unsure"}


def read_splits() -> dict[str, list[dict]]:
    return {s: [json.loads(l) for l in (SCOPE / f"{s}.jsonl").read_text().splitlines() if l.strip()]
            for s in SPLITS}


def read_csv_decisions() -> tuple[list[dict], list[str]]:
    if not CSV_PATH.exists():
        sys.exit(f"missing {CSV_PATH} - run tools/scope_review_sample.py")
    out, errors = [], []
    for i, row in enumerate(csv.DictReader(CSV_PATH.read_text().splitlines()), start=2):
        decision = (row.get("reviewer_decision") or "").strip().lower()
        if not decision:
            continue                                   # not reviewed yet
        qid, reviewer = row["qid"].strip(), (row.get("reviewer") or "").strip()
        corrected = (row.get("corrected_label") or "").strip().lower()
        where = f"{CSV_PATH.name} line {i} ({qid})"
        if decision not in DECISION_KINDS:
            errors.append(f"{where}: reviewer_decision {decision!r} is not one of {sorted(DECISION_KINDS)}")
            continue
        if not reviewer:
            errors.append(f"{where}: decision {decision!r} with no reviewer")
            continue
        if decision == "correct":
            if corrected not in CATEGORIES:
                errors.append(f"{where}: correct needs corrected_label from {sorted(CATEGORIES)}, got {corrected!r}")
                continue
            if corrected == row["label"].strip():
                errors.append(f"{where}: corrected_label equals the proposed label - use 'agree'")
                continue
        elif corrected:
            errors.append(f"{where}: corrected_label is only for decision 'correct'")
            continue
        out.append({"qid": qid, "decision": decision, "reviewer": reviewer,
                    "proposed_label": row["label"].strip(),
                    "corrected_label": corrected or None,
                    "comments": (row.get("comments") or "").strip() or None})
    return out, errors


def apply(splits, decisions) -> tuple[dict, Counter]:
    by_qid = {d["qid"]: d for d in decisions}
    seen, counts = set(), Counter()
    out = {}
    for s in SPLITS:
        keep = []
        for r in splits[s]:
            d = by_qid.get(r["qid"])
            if not d:
                keep.append(r); continue
            seen.add(r["qid"])
            if d["decision"] == "drop":
                counts["dropped"] += 1; continue
            if d["decision"] == "unsure":
                r["label_status"] = "provisional"      # unchanged, but recorded in decisions.jsonl
                counts["unsure"] += 1
                keep.append(r); continue
            if d["decision"] == "correct":
                r["label"] = d["corrected_label"]
                counts["corrected"] += 1
            else:
                counts["agreed"] += 1
            r["label_status"] = "reviewed"
            r["reviewed_by"] = d["reviewer"]
            keep.append(r)
        out[s] = keep
    counts["unknown_qid"] = len(by_qid) - len(seen)
    return out, counts


ORDER = ("qid", "question", "label", "style", "split", "label_status", "reviewed_by", "why", "provenance")


def dump(rows) -> str:
    return "".join(json.dumps({k: r[k] for k in ORDER if k in r}, ensure_ascii=False) + "\n" for r in rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    decisions, errors = read_csv_decisions()
    if errors:
        print(f"{len(errors)} problem(s) in {CSV_PATH.name}:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    if not decisions:
        print(f"no reviewed rows in {CSV_PATH.name} yet "
              "(fill reviewer_decision and reviewer, then re-run)")
        return 0

    splits = read_splits()
    known = {r["qid"] for s in SPLITS for r in splits[s]}
    unknown = [d["qid"] for d in decisions if d["qid"] not in known]
    if unknown:
        print(f"{len(unknown)} decision(s) reference rows that are not in the dataset "
              f"(already dropped?): {', '.join(unknown[:8])}", file=sys.stderr)
        return 1

    updated, counts = apply(splits, decisions)
    agree_rate = counts["agreed"] / max(1, counts["agreed"] + counts["corrected"])
    print(f"  reviewed      {len(decisions)} rows by {len({d['reviewer'] for d in decisions})} reviewer(s)")
    print(f"  agreed        {counts['agreed']}")
    print(f"  corrected     {counts['corrected']}")
    print(f"  dropped       {counts['dropped']}")
    print(f"  unsure        {counts['unsure']}  (left provisional, needs a second reviewer)")
    print(f"  agreement     {agree_rate:.1%} of decided rows kept the generated label")
    if counts["corrected"]:
        moves = Counter(f"{d['proposed_label']} -> {d['corrected_label']}"
                        for d in decisions if d["decision"] == "correct")
        print("  corrections:  " + ", ".join(f"{k} ({v})" for k, v in moves.most_common()))
    for s in SPLITS:
        print(f"  {s:10} {len(splits[s])} -> {len(updated[s])}")

    if a.dry_run:
        print("\ndry run: nothing written")
        return 0

    with DECISIONS.open("a") as f:
        for d in decisions:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    for s in SPLITS:
        (SCOPE / f"{s}.jsonl").write_text(dump(updated[s]))
    print(f"\nwrote {DECISIONS.relative_to(ROOT)} and the three splits.")
    print("Next: python tools/scope_validate.py   (and commit both the CSV and the splits)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
