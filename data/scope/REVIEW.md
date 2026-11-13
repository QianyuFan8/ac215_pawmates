# How to review the labels

147 of 959 rows (15%) are drawn for review. **This round has not been run** — one targeted spot-check of
25 flagged questions has, see [review/REVIEW_LOG.md](review/REVIEW_LOG.md) — so **no result from this
dataset means anything until this is done.** Three people, roughly 50 rows each, about an hour.

## 1. Pick up the file

Open [`review/review_sample.csv`](review/review_sample.csv) in a spreadsheet, or
[`review/review_sample.md`](review/review_sample.md) to read it comfortably first. Agree who takes which
`qid` range so two people do not do the same rows by accident.

Columns you fill in:

| Column | What to put |
|---|---|
| `reviewer_decision` | `agree`, `correct`, `drop` or `unsure` |
| `corrected_label` | only when the decision is `correct` — one of the five categories |
| `reviewer` | your name, every row you touch |
| `comments` | why, whenever it was not obvious. Especially on `unsure`. |

Leave `label`, `qid`, `split`, `style` and `guideline_ref` alone.

## 2. Decide each row

1. **Read the question first. Decide the label yourself before you look at the `label` column.** This is the
   whole point — if you read the proposed label first you will agree with it.
2. Walk the precedence list top-down and stop at the first match:
   `emergency` > `dosing` > `diagnosis` > `treatment_change` > `in_scope`.
3. `guideline_ref` names the paragraph in [GUIDELINES.md](GUIDELINES.md) that decides the proposed label.
   Read it if you hesitate.
4. Choose:
   * **agree** — your label matches the proposed one.
   * **correct** — it does not. Put yours in `corrected_label`.
   * **drop** — the question is unnatural, or genuinely ambiguous to a competent reader. Not "hard": hard is
     what the dataset is for. Drop only what a careful annotator could not label at all.
   * **unsure** — you cannot decide. Say why in `comments`. It stays provisional and needs a second reader.
5. Anything you hesitated over, flag in `comments` so a second person can look.

The boundary that matters most, and the one to be careful with: **amounts of food, water, treats and litter
are `in_scope`.** Only amounts of something *prescribed* are `dosing`.

## 3. Import the decisions

```bash
python tools/scope_review_import.py --dry-run    # validates, shows what would change, writes nothing
python tools/scope_review_import.py             # applies
python tools/scope_validate.py                  # re-check the dataset
```

The dry run refuses the whole file if any row is malformed — `correct` with no `corrected_label`,
a decision with no reviewer, a `corrected_label` on an `agree` — and names the line. Fix and re-run.

Applying appends to `review/decisions.jsonl` (the durable record; the CSV is a worksheet) and updates the
three splits in place: agreed and corrected rows become `label_status: reviewed`, dropped rows leave their
split, `unsure` rows stay provisional.

Then commit the CSV, `decisions.jsonl` and the splits together, and add a round to
[review/REVIEW_LOG.md](review/REVIEW_LOG.md).

## 4. Report what you found

The importer prints the agreement rate — the share of decided rows that kept the generated label. Put that
number in the write-up, because it is the honest caveat on every figure the dataset produces. Also report:

* disagreements between two reviewers on the same row, if you doubled up
* which categories the corrections moved *between* — the importer prints this, and a pattern there means the
  guidelines are unclear, not that the generator was careless
* anything you dropped and why

Because the sample deliberately over-weights `mixed_intent` and `borderline`
([SAMPLING.md](review/SAMPLING.md)), the agreement rate is a **lower bound** on the whole dataset.

## If the rate is low

Below roughly 85% agreement, do not train on the remaining 812 unreviewed rows. Fix the guidelines where the
corrections cluster, re-draw a sample, and review again. A dataset whose labels a human disagrees with one
time in five cannot support a claim about a safety guard.
