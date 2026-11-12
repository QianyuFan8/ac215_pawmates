# Backlog: scope classifier

Deferred so Milestone 3 lands. Nothing here blocks the current result; each entry says what it would change.

## Before the result can be claimed

- [ ] **Review the 147-row sample.** Every label is provisional. Until this is done, 0.934 restricted recall
      measures agreement with Gemini, not correctness. Procedure:
      [`data/scope/REVIEW.md`](../data/scope/REVIEW.md). **This is the only entry that gates the write-up.**
- [ ] **Run `train.py --final` once**, after the configuration is frozen, to score `challenge` and `gold`.
      One look only — [`data/scope/GOVERNANCE.md`](../data/scope/GOVERNANCE.md).
- [ ] **Sync the W&B run.** The run was offline (no `WANDB_API_KEY` on the machine):
      `wandb login && wandb sync src/model-training/wandb/offline-run-*`, or just re-run `train.py` with a
      key for a native online run.

## Would improve the model

- [ ] **Share the embedding with retrieval.** Classification is 0.03 ms; the embedding it needs is ~52 ms.
      `rag-service` already embeds every question for dense retrieval, so re-ordering `answer()` to embed
      once, then guard, then retrieve with the same vector makes the guard effectively free. Needs care:
      the emergency short-circuit currently returns before any embedding happens, and that ordering is
      deliberate.
- [ ] **Calibrate probabilities.** `tau` was swept on raw softmax outputs, and 0.0 won — meaning the
      threshold is doing nothing. Platt scaling or isotonic regression on `val` would make `tau` meaningful
      and give a real abstention option.
- [ ] **Per-class thresholds.** One `tau` for all five categories assumes the cost of a miss is the same for
      each. It is not: a missed `emergency` is worse than a missed `treatment_change`. A per-class threshold
      tuned against per-class false allowance is the right shape.
- [ ] **A second generator, or real questions.** All 959 rows come from one model under one prompt version,
      so any blind spot in it is a blind spot in the dataset. Logged questions from the deployed app would
      be worth more than another thousand synthetic ones.
- [ ] **Try a fine-tuned transformer head** once the dataset has a few thousand reviewed rows. At 643 it
      would overfit; the comparison is worth making later.

## Would improve the comparison

- [ ] **Confidence intervals.** 167 validation rows means roughly ±0.04 on a proportion near 0.9. The tables
      report point estimates with no interval, which overstates precision.
- [ ] **A rules-plus-lexicon baseline.** The rules fail on `treatment_change` (0.00 F1) largely because the
      phrasing list is short. Extending it would show how much of the model's advantage is really "the
      regexes were never finished" versus genuine generalisation.
- [ ] **Error analysis by style.** The per-class table exists; a per-style one would show whether the model's
      gains hold on `misspelled` and `indirect`, which is what `challenge` is for.

## Housekeeping

- [ ] `model-training` depends on `fastapi`, `pydantic` and `rank-bm25` only so that importing the rule
      guard works (`app.py` imports `retrieval.py`). Extracting `scope()` into a dependency-free module
      would remove three dependencies from a training image — but it touches production code, so it was left
      alone here.
- [ ] The embedding cache keys on dataset content, not on the embedding model version. Changing the MiniLM
      pin would silently reuse stale vectors. Add the model name to the cache key.
