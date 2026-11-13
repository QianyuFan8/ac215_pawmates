# Backlog: Record & Reconcile agent

Found by the evaluation in [AGENT_EVALUATION.md](AGENT_EVALUATION.md) and deliberately not fixed there.
Each entry says what it would change and what the evidence for it is.

## Would raise the numbers most

- [ ] **Ordinal dates in `timeparse.resolve`.** *"my weight note from the ninth"* resolves to `None`, so a
      correction naming an earlier date becomes a new event (case11 m13). `resolve_since` already parses
      ordinals with its `ORD` table; `resolve` does not use it. Also: when a correction names a date, search
      for the target event by that date rather than within `CORRECTION_SPAN` (14 h) of the note.
      **The highest-value item here.** Skipped because it changes event times in every case and wanted room
      to validate.
- [ ] **A development case for `similar_but_separate` on an administration type.** The `additional` cue has
      no development evidence at all — the corpus exercises it only in case12 m06, the note it was written
      for. `similar_but_separate` exists in case01 m06, but on vomiting, where the rule does not apply.
      Until a dev case covers it, the fix is unvalidated.
- [ ] **Disambiguate "bowl".** `water_intake` needs `water bowl` or `bowls of water`, so *"only about one
      bowl"* (case11 m06) matches nothing and the conflict is never raised. A bare `bowls?` would misfire on
      *"sat by the bowl begging for more"* (case02 m04, an appetite note), so the bowl has to be resolved
      from context — the nearest of "water"/"food"/"drink" in the sentence, or the attribute the span
      already produced.
- [ ] **`supplement` has never once been predicted** — 0 of 2 gold instances, 0 predictions across 13 cases.
      Both instances (case04 m04, case07 m03) add detail to an event from a previous day and both fail at
      extraction, so it is not yet known whether the decision path works at all.
- [ ] **Measure the LLM extractor.** Every number in the evaluation is the keyword baseline, because no
      `LLM_API_KEY` was available. `LLM_API_KEY=... python tools/evaluate_agent.py` is the same command;
      the comparison is the point of the condition packs' "rules were written for CKD" caveat.

## Evaluation harness

- [ ] **Compare attribute values in the timeline check.** It compares event type, occurrence day, version
      count and uncertain fields. An event with the right shape and a wrong `volume_ml` counts as matched,
      which is how three missing volumes went unnoticed until the fluid-session investigation.
- [ ] **Score the clarification questions.** `clarifications_gold.jsonl` holds the expected question text
      and `gold_resolution`; the evaluation uses the resolution to drive the run but never checks the
      question the agent actually asked, which is the part a caregiver reads.
- [ ] **Report a confidence interval, or stop reporting percentages on 28 decisions.** One note moves the
      held-out figure by 3.6 points.
- [ ] **Fold ASR into one end-to-end number.** `tools/asr_wer_eval.py` measures transcription and
      `evaluate_case.py` reads gold transcripts; nothing measures the agent on what speech-to-text actually
      produced, which is what the deployed voice path does.

## Smaller

- [ ] **`_attrs` has no `medication` branch.** Medication events carry `{}` — no drug, no dose, no
      given/partial — so the gold `attributes.given` in case13 m07 can only ever be matched by the
      conflict's own value. Now that the care plan names the drug, the attributes are extractable.
- [ ] **`cues["different"]` barely does anything for precise times.** With a *different / separate / again*
      cue and an exact or approx time, `reconcile._decide` keeps matches closer than `SAME_EPISODE` — which
      is every match that survived the overlap test, so the cue has no effect; for vaguer times it drops all
      matches, which is what turns case10 m11 (a real conflict) into a new event. The branch reads as though
      the condition were meant to be inverted. Left alone: changing it moves cases in both directions and
      needs its own evaluation.
- [ ] **Event-type accuracy is 83%** on events the agent did create. The per-type confusions are not broken
      out anywhere; `evaluate_case.py` has the data to print a confusion matrix.
- [ ] **`WORDNUM` and `timeparse.NUM` are two number tables** in two modules, now with overlapping contents
      after `_spoken_int` was added. One of them should import the other.
