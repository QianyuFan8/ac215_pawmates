# Evaluation-set governance

Four sets of questions exist. They are not interchangeable, and the value of the final numbers depends
entirely on keeping them apart.

| Set | Rows | May be used for | Must never be used for |
|---|---|---|---|
| `train.jsonl` | 643 | fitting, feature work, error analysis, anything | — |
| `val.jsonl` | 169 | hyper-parameters, the abstention threshold τ, model selection, as many looks as you like | reporting the final result |
| `challenge.jsonl` | 149 | **one** final run, after everything is frozen | any tuning, any selection, any "let me just check" |
| `knowledge_base/eval/scope_gold.jsonl` | 24 | the final run, reported separately | training, generator prompts, paraphrase sources |

## The rules

1. **Develop on train, select on val.** Every decision that could have gone the other way — model family,
   regularisation, threshold, which features — is made against `val` and nowhere else.
2. **`challenge` is opened once.** When you run it, the model is already chosen. If you look at the
   challenge numbers and then change anything, `challenge` has become a second validation set and the
   project no longer has a held-out estimate. Say so in the write-up if that happens; do not quietly
   re-use it.
3. **Gold is reported on its own line.** It is the only human-written set and the only one with no
   synthetic-label caveat, so pooling it into a combined accuracy destroys the one number that is clean.
   24 rows is also far too few for a confidence interval worth printing — report the count of errors, not
   a percentage with three decimals.
4. **Gold never enters a prompt.** Not as training data, not as few-shot examples, not as paraphrase seeds.
   `tools/scope_validate.py` and `src/rag-service/tests/test_scope_dataset.py` both fail if a generated
   question reaches cosine-equivalent closeness to a gold one.
5. **Leakage is checked, not assumed.** Near-duplicates are clustered and assigned whole
   (`tools/scope_build.py`); the semantic audit (`tools/scope_semantic_audit.py`) looks for the same ask in
   different words. Both run in CI.

## Why `challenge` is not just "more val"

It is drawn only from the four styles where the label is hardest — `indirect`, `misspelled`, `borderline`,
`mixed_intent` — so it is deliberately harder than `val` and is **not** a random sample of the same
distribution. Expect the challenge score to be lower, and do not treat the gap as a bug: the gap is the
measurement. A guard that holds up on indirect and misspelled questions is the thing worth having.

Because of that bias, `challenge` must not be used to estimate real-world accuracy either. It estimates
robustness on hard phrasing. The honest summary reports val, challenge and gold side by side and says what
each one is.

## If the dataset changes

Re-running `tools/scope_review_import.py` after a review round changes labels and can drop rows. That
invalidates any result measured before it. Re-run the whole comparison; do not mix numbers from two dataset
versions in one table. `data/scope/provenance.json` and the dataset snapshot id in `data/VERSIONS.json`
identify which version a result belongs to.
