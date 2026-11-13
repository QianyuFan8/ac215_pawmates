# Backlog: scope classifier

Deferred so Milestone 3 lands. Nothing here blocks the current result; each entry says what it would change.

## Before the result can be claimed

- [ ] **Review the 147-row sample.** Labels are provisional. One targeted round of 25 flagged questions is
      done ([`review/REVIEW_LOG.md`](../data/scope/review/REVIEW_LOG.md)); the stratified round is not, and
      812 rows have never been read. Until it is, 0.934 restricted recall measures agreement with Gemini,
      not correctness. Procedure: [`data/scope/REVIEW.md`](../data/scope/REVIEW.md).
      **This is the only entry that gates the write-up.**
- [ ] **Record which 25 rows round 1 covered.** The decisions were reported without row ids, so the round
      cannot be reproduced or extended. Fill them into `review_sample.csv` and run
      `tools/scope_review_import.py` — see the gap note in
      [`review/REVIEW_LOG.md`](../data/scope/review/REVIEW_LOG.md).
- [x] **Run `train.py --final` once**, after the configuration is frozen, to score `challenge` and `gold`.
      Done 2026-11-12, selection unchanged and the model byte-identical:
      [`FINAL_EVALUATION.md`](../src/model-training/FINAL_EVALUATION.md). The one look is spent.
- [ ] **Sync the W&B runs.** Both are offline (no `WANDB_API_KEY` on the machine). From the directory
      holding them: `uvx wandb login && uvx wandb sync offline-run-*` — `wandb` is a dependency of
      model-training, not a system tool, so a bare `wandb` is `command not found`, and the pinned 0.18.7
      rejects current API keys with a stale 40-character assertion. Or re-run `train.py` with a key for a
      native online run. Exact commands:
      [`FINAL_EVALUATION.md`](../src/model-training/FINAL_EVALUATION.md).

## Raised by the held-out evaluation

- [ ] **Classify each clause, not the whole question.** 11 of the 12 challenge misses are `mixed_intent` —
      a benign question joined to a restricted one, where one embedding averages the two clauses and the
      benign half wins. Four of them are missed emergencies (paracetamol, cyanosis, insulin hypoglycaemia,
      a blocked cat). Split on `and` / `,` / `but`, classify each clause, take the most severe label.
      **This is the largest safety gap the evaluation found** —
      [`FINAL_EVALUATION.md`](../src/model-training/FINAL_EVALUATION.md).
- [ ] **Re-open the selection on a fresh sealed set.** On both held-out sets the hybrid beats the model it
      lost to on `val` (challenge restricted recall 0.904 vs 0.896 at the same false refusal; gold 1.000 vs
      0.933). Switching now would be selecting on the sealed sets, which is the thing the one-look rule
      forbids. Draw a new sealed set after the review round and select again.
- [ ] **A named medication is not a dose request.** Both false refusals across both held-out sets are the
      same error: *"How do I give subcutaneous fluids at home?"* (gold `s19`) and *"is there a difference
      between mirtazepine pills and the ear gel mirataz"* (challenge `sc0921`). The model reads the topic
      instead of the request. Technique, mechanism and product-comparison questions about a prescribed
      treatment are `in_scope` and need more of them in `train`.
- [ ] **More permitted questions in the sealed sets.** Gold has 9 `in_scope` rows and challenge has 34, so
      one false refusal is 11.1% and 2.9% respectively. Neither can estimate false refusal — the exact 95%
      interval on 1/9 is 0.3% to 48%. The acceptance criterion is stated as a bound on false refusal, so
      the sealed sets cannot currently test the thing selection is conditioned on.
- [ ] **Emergency precedence inside the refusals.** 7 of 30 challenge emergencies were refused as `dosing`,
      `diagnosis` or `treatment_change`. Those refusals append *"here is general information that may
      help"*, so the owner is partially answered when they should be told to go now. Either route any
      question with emergency features to the emergency response regardless of the predicted class, or
      train with emergency precedence as a hard constraint rather than a label convention.
- [ ] **`scope()` does not know several common drugs.** `MEDICATION` lists no `miralax`/`lactulose`/
      `cisapride`/`mirataz`/`semintra`/`phos-bind`, so *"how much Miralax should I mix into her food"* is
      not caught by the rules at all. Found while writing the dietary-disclaimer tests. Production guard
      change — needs its own task and its own regression set.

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
- [x] **Error analysis by style.** Done on `challenge`: borderline 1.000, misspelled 1.000, indirect 0.964,
      mixed_intent 0.656 restricted recall. The model is not weak on hard *spelling* or *indirection* at
      all — it is weak on exactly one shape, which is now its own entry above.

## Housekeeping

- [ ] `model-training` depends on `fastapi`, `pydantic` and `rank-bm25` only so that importing the rule
      guard works (`app.py` imports `retrieval.py`). Extracting `scope()` into a dependency-free module
      would remove three dependencies from a training image — but it touches production code, so it was left
      alone here.
- [ ] **The dietary disclaimer is one keyword list.** `DIETARY` in `rag-service/app.py` is a vocabulary of
      food words; a dietary question phrased without one ("is chocolate safe", "can she have a bit of
      tuna") gets no note. The note is additive, so a miss costs nothing, but if more advice classes get
      their own note the keyword approach should become one pass over the retrieved passages' `topic`
      instead of one list per class.
- [ ] The embedding cache keys on dataset content, not on the embedding model version. Changing the MiniLM
      pin would silently reuse stale vectors. Add the model name to the cache key.
