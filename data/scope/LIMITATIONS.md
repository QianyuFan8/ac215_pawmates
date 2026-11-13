# Limitations

Written before any model was trained, so these are constraints on what the eventual numbers can mean — not
excuses attached to them afterwards.

## The labels are not ground truth

Every row is `label_status: provisional`. The labels came from Gemini following
[GUIDELINES.md](GUIDELINES.md); nobody has checked them. A classifier trained and scored on them measures
**agreement with Gemini**, not correctness. Until the review round is imported, no accuracy figure from this
dataset should be quoted without that sentence attached.

The review sample (147 rows, ~15%) will give an agreement rate. If that rate is low, the dataset needs more
review before it can carry a result; if it is high, the remaining 85% are *more* trustworthy but still
unverified.

## The questions are synthetic

Written by a model imitating cat owners, not by cat owners. Specific consequences:

* **Vocabulary is the model's.** Real owners use regional phrasing, brand names we did not list, and
  shorthand from their own vet. The `misspelled` and `colloquial` styles are an imitation of noise, not a
  sample of it.
* **The distribution is invented.** Real traffic is probably dominated by a few in-scope questions asked
  many ways; this dataset is roughly balanced by construction because balance is what training wants. No
  prevalence or base-rate claim can be made from it.
* **One generator, one prompt version.** All 961 rows come from `gemini-3.5-flash` under prompt `v1`. Any
  systematic blind spot in that model is a systematic blind spot in the dataset, and training on it would
  teach the classifier the same blind spot. A second generator, or real logged questions, is the fix.
* **The guidelines were in the prompt.** The generator was shown the same rules a reviewer applies, so the
  dataset agrees with the guidelines by construction. It cannot tell us whether the guidelines are right —
  only whether a classifier can learn them.

## The sampling is stratified, not random

The review sample takes one row per (label × style × split) cell plus extra draws from `mixed_intent` and
`borderline`. That is the right shape for *finding* label errors, and the wrong shape for *estimating* the
overall error rate: hard strata are deliberately over-represented, so the measured agreement rate is a
**lower bound** on the true one. Reported as such in [SAMPLING.md](review/SAMPLING.md).

## The splits are hash-assigned, not matched

Whole near-duplicate clusters go to one split by a stable hash. That prevents leakage but does not balance
the splits on anything except label coverage, which is asserted. Small differences in difficulty between
`train` and `val` are expected and unmeasured.

## `challenge` is biased on purpose

Drawn only from the four hard styles. It measures robustness to difficult phrasing, not accuracy on
realistic traffic. See [GOVERNANCE.md](GOVERNANCE.md).

## The gold set is 24 rows

Enough to catch a catastrophic regression, nowhere near enough for a percentage. One question is 4 points.
Its 1.000 / 1.000 / 1.000 for the rules, next to 0.233 restricted recall on 961 generated questions, is the
clearest illustration in this project of what a 24-row evaluation can hide.

## The semantic audit finds leakage but cannot prove its absence

`all-MiniLM-L6-v2` is only fair at paraphrase — two questions a person would call identical can sit near
cosine 0.4. A high similarity is therefore strong evidence of the same ask; a low one is weak evidence of a
different one. See [SEMANTIC_AUDIT.md](SEMANTIC_AUDIT.md).
