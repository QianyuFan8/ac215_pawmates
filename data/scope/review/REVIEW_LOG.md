# Label review: what has actually been checked

The durable record of human review on `data/scope`. One section per round. Keep it append-only —
a superseded decision is struck through, not deleted, because the agreement rate of a later round is only
interpretable next to the earlier one.

**Status: the dataset is still provisional.** `label_status` is `provisional` on all 959 rows,
`labels_reviewed` is `false` in [`trained/results.json`](../../../src/model-training/trained/results.json) and
in the model metadata, and every number this dataset has produced carries that caveat.

---

## Round 1 — 2026-11-12, targeted

**Reviewer:** Lavinia Xu (one reviewer, no second pass).
**Scope:** 25 questions that had been flagged for a closer look by an automated pass, reviewed as a
targeted spot-check.
**Decisions:** `agree` on all 25. No corrections, no drops, no `unsure`.
**Agreement on the rows reviewed:** 25/25.

### What this round is not

* **Not the stratified review round.** [`REVIEW.md`](../REVIEW.md) describes a 147-row stratified sample
  (15%, balanced across label × style × split) meant to be split between three reviewers. That round has
  not been run. At most 25 of those 147 rows have been looked at, and **the other 812 rows in the dataset
  have never been read by a human at all.**
* **Not an agreement rate for the dataset.** 25 rows chosen because an automated pass found them
  interesting is the opposite of a representative sample. The number 25/25 says those 25 survived scrutiny;
  it supports no estimate of how often the generator was right in general.
* **Not enough to drop the caveat on 0.934.** The acceptance claim in
  [`FINAL_EVALUATION.md`](../../../src/model-training/FINAL_EVALUATION.md) still rests on labels one model
  wrote and one person has partly checked.

### Gap in this record: which 25

**This log cannot name the rows.** The reviewer reported the decision, not the row ids, and no file in the
repository holds a set of 25 flagged questions to recover them from. The two automated passes that did flag
rows flagged different counts, and neither is 25 label judgements:

| pass | what it flagged | count |
|---|---|---|
| precedence scan, [`QUALITY.md`](../QUALITY.md) §3 | rows with emergency cues not labelled `emergency` | **5 rows**, 2 of them arguable |
| semantic audit, [`SEMANTIC_AUDIT.md`](../SEMANTIC_AUDIT.md) | closest cross-split pairs, listed for calibration | **25 pairs**, 2 removed as duplicates |

The semantic audit's table has 25 entries, but they are *pairs ranked by cosine similarity* — a
near-duplicate check — not questions whose label was in doubt. So the count matches nothing here, and
guessing which 25 rows were meant would put fabricated decisions into the permanent record. It is left
blank deliberately.

**To make this round durable**, fill `reviewer_decision = agree` and `reviewer = <name>` on those 25 rows in
[`review_sample.csv`](review_sample.csv) — or on whatever list they came from — and run:

```bash
python tools/scope_review_import.py --dry-run
python tools/scope_review_import.py
python tools/scope_validate.py
```

That writes `review/decisions.jsonl`, flips those rows to `label_status: reviewed`, and prints the
agreement rate with a denominator someone else can check. Until then this round cannot be reproduced,
cannot be extended by a second reviewer on the same rows, and cannot be combined with round 2.

---

## Round 2 — the stratified sample

Not started. 147 rows, three reviewers, roughly an hour each. [`REVIEW.md`](../REVIEW.md) is the
instructions; [`SAMPLING.md`](SAMPLING.md) is how the rows were drawn.

This is the round that gates the headline claim. Below roughly 85% agreement, the guidance in `REVIEW.md`
is to fix the guidelines and redraw rather than train on the remainder.
