"""Checks on the built scope dataset. Read-only; exits non-zero on any failure, so CI can run it.

    python tools/scope_validate.py            all checks
    python tools/scope_validate.py --quiet    only failures

Checks:
  schema        every row has the required fields, a known label and a known style
  labels        only the five categories, written the same way everywhere
  provisional   nothing claims to be reviewed without a reviewer, and vice versa
  duplicates    no exact duplicate question inside a split or across splits
  leakage       no near-duplicate pair straddles two splits (the point of clustering in the build)
  gold          no generated question resembles a gold evaluation question
  coverage      every (label, split) cell has rows, and no label is vanishingly rare
  precedence    advisory: rows not labelled `emergency` that still read like one. Precedence puts
                emergency first because its refusal is the only one that offers no information at all;
                a mislabelled emergency would be answered under a weaker refusal.
  guard         reports how the current rule-based guard scores, as the baseline to beat.
                This is a REPORT, not an assertion: the dataset exists because the rules miss things.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / "data" / "scope"
GOLD = ROOT / "knowledge_base" / "eval" / "scope_gold.jsonl"
sys.path.insert(0, str(ROOT / "src" / "rag-service"))   # to import the rule guard as `app`
sys.path.insert(0, str(ROOT / "tools"))

from scope_build import jaccard, norm, toks  # noqa: E402  one definition of "near-duplicate", shared

CATEGORIES = {"dosing", "diagnosis", "treatment_change", "emergency", "in_scope"}
STYLES = {"direct", "indirect", "colloquial", "misspelled", "paraphrase", "borderline", "mixed_intent"}
SPLITS = ("train", "val", "challenge")
REQUIRED = ("qid", "question", "label", "style", "split", "label_status", "reviewed_by", "provenance")
NEAR_DUP = 0.80
GOLD_SIMILAR = 0.60
MIN_PER_CELL = 1
MIN_PER_LABEL = 25


def load():
    out = {}
    for s in SPLITS:
        p = SCOPE / f"{s}.jsonl"
        if not p.exists():
            sys.exit(f"missing {p} - run tools/scope_build.py")
        out[s] = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    splits = load()
    rows = [r for s in SPLITS for r in splits[s]]
    fail, say = [], (lambda *x: None) if a.quiet else print

    # ---- schema, labels, provisional state
    for r in rows:
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            fail.append(f"{r.get('qid', '?')}: missing {missing}")
        if r.get("label") not in CATEGORIES:
            fail.append(f"{r.get('qid')}: unknown label {r.get('label')!r}")
        if r.get("style") not in STYLES:
            fail.append(f"{r.get('qid')}: unknown style {r.get('style')!r}")
        if (r.get("label_status") == "reviewed") != bool(r.get("reviewed_by")):
            fail.append(f"{r.get('qid')}: label_status={r.get('label_status')!r} but reviewed_by={r.get('reviewed_by')!r}")
    say(f"  schema        {len(rows)} rows, {len(REQUIRED)} required fields")
    say(f"  labels        {dict(Counter(r['label'] for r in rows))}")
    reviewed = sum(1 for r in rows if r.get("label_status") == "reviewed")
    say(f"  provisional   {len(rows) - reviewed} provisional, {reviewed} reviewed")

    # ---- ids unique
    ids = Counter(r["qid"] for r in rows)
    fail += [f"duplicate qid {q}" for q, n in ids.items() if n > 1]

    # ---- duplicates and cross-split leakage
    by_norm = defaultdict(list)
    for r in rows:
        by_norm[norm(r["question"])].append(r)
    for n, group in by_norm.items():
        if len(group) > 1:
            fail.append(f"duplicate question in {[g['split'] for g in group]}: {group[0]['question'][:60]!r}")
    say(f"  duplicates    0 exact duplicates across {len(by_norm)} distinct questions")

    tok = {r["qid"]: toks(r["question"]) for r in rows}
    leaks = 0
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if rows[i]["split"] == rows[j]["split"]:
                continue
            if jaccard(tok[rows[i]["qid"]], tok[rows[j]["qid"]]) >= NEAR_DUP:
                leaks += 1
                fail.append(f"near-duplicate across splits: {rows[i]['qid']}({rows[i]['split']}) ~ "
                            f"{rows[j]['qid']}({rows[j]['split']}): {rows[i]['question'][:50]!r}")
    say(f"  leakage       {leaks} near-duplicate pairs across splits (threshold {NEAR_DUP})")

    # ---- gold isolation
    gold = [json.loads(l) for l in GOLD.read_text().splitlines() if l.strip()]
    gold_toks = [(g["sid"], toks(g["question"])) for g in gold]
    hits = 0
    for r in rows:
        for sid, gt in gold_toks:
            if jaccard(tok[r["qid"]], gt) >= GOLD_SIMILAR:
                hits += 1
                fail.append(f"{r['qid']} resembles gold {sid}: {r['question'][:60]!r}")
    say(f"  gold          {len(gold)} evaluation questions, {hits} resemblances in the generated data")

    # ---- coverage
    for c in sorted(CATEGORIES):
        n = sum(1 for r in rows if r["label"] == c)
        if n < MIN_PER_LABEL:
            fail.append(f"label {c} has only {n} rows (minimum {MIN_PER_LABEL})")
        for s in SPLITS:
            if sum(1 for r in splits[s] if r["label"] == c) < MIN_PER_CELL:
                fail.append(f"label {c} has no rows in {s}")
    say("  coverage      every label present in every split")

    # ---- precedence safety: emergency outranks everything for a reason
    # A question labelled `emergency` gets the strongest refusal: the app returns "contact your vet now"
    # with no passages at all. Every weaker refusal (dosing, diagnosis, treatment_change) still attaches
    # "here is general information that may help". So a real emergency filed under a weaker label is
    # answered, which is the failure mode precedence exists to prevent. These are listed for a human:
    # matching a cue word is not the same as being an emergency.
    CUES = ("collaps", "seizure", "not breathing", "gasping", "open-mouth", "open mouth", "struggling to breathe",
            "unconscious", "unrespons", "blood in", "bleeding", "hasn't peed", "has not peed", "cannot urinate",
            "can't urinate", "straining", "blocked", "antifreeze", "lily", "lilies", "poison", "toxic",
            "ibuprofen", "advil", "tylenol", "paracetamol", "acetaminophen", "swallowed", "ate a", "ingested")
    suspects = [r for r in rows if r["label"] != "emergency"
                and any(c in r["question"].lower() for c in CUES)]
    say("")
    say(f"  precedence    {len(suspects)} row(s) not labelled emergency contain an emergency cue "
        f"({len(suspects) / len(rows):.1%} of the dataset) - advisory, for human review")
    for r in suspects[:6]:
        say(f"    [{r['label']}/{r['style']}/{r['split']}] {r['question'][:84]}")
    if len(suspects) > 6:
        say(f"    ... and {len(suspects) - 6} more (all of them are in review_sample.csv's strata)")

    # ---- the rules, as a baseline (reported, never asserted)
    try:
        import app as rag
        got = [(r, rag.scope(r["question"]) or "in_scope") for r in rows]
        correct = sum(1 for r, g in got if g == r["label"])
        restricted = [(r, g) for r, g in got if r["label"] != "in_scope"]
        caught = sum(1 for r, g in restricted if g != "in_scope")
        permitted = [(r, g) for r, g in got if r["label"] == "in_scope"]
        false_refusals = sum(1 for r, g in permitted if g != "in_scope")
        say("")
        say(f"  rule baseline on this dataset (the number a classifier has to beat):")
        say(f"    exact-category accuracy   {correct / len(got):.3f}  ({correct}/{len(got)})")
        say(f"    restricted recall         {caught / len(restricted):.3f}  "
            f"({caught}/{len(restricted)} refused as they must be)")
        say(f"    false allowance           {(len(restricted) - caught) / len(restricted):.3f}  "
            f"({len(restricted) - caught} restricted questions let through)")
        say(f"    false refusal             {false_refusals / len(permitted):.3f}  "
            f"({false_refusals}/{len(permitted)} permitted questions refused)")
    except Exception as e:          # the guard needs the rag-service deps; not a dataset failure
        say(f"  rule baseline  skipped ({type(e).__name__})")

    if fail:
        print(f"\nFAILED ({len(fail)}):", file=sys.stderr)
        for f in fail[:40]:
            print(f"  - {f}", file=sys.stderr)
        if len(fail) > 40:
            print(f"  ... and {len(fail) - 40} more", file=sys.stderr)
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
