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

## Pipeline

- [ ] **Render metrics in the Vertex UI.** `evaluate` declares a `system.Metrics` output and writes JSON to
      it, which makes it a downloadable artifact but does not populate Vertex's metrics pane - that reads
      artifact *metadata*, which a container component sets by writing an `executor_output.json` to the
      `{{$.outputs.output_file}}` placeholder. KFP has no typed way to request that placeholder from
      `ContainerSpec`, so it would mean passing the literal string and depending on the launcher
      substituting it. The three headline numbers are output *parameters* instead, which Vertex does show.
- [ ] **A model-registry step.** The pipeline writes `scope_model.json` to the bucket and stops. Uploading
      it to the Vertex AI Model Registry would give versioning and a lineage link - but the model is 52 KB
      of JSON that nothing serves yet, so a registry entry would be ceremony until the guard is wired in.
- [ ] **Shrink the training image.** 1.6 GB, and pulling it three times is most of the pipeline's 14-minute
      wall clock while the actual work is ~1 s of fitting and ~2 min of embedding. Most of the weight is
      chromadb's dependency tree, pulled in only for `DefaultEmbeddingFunction`. Using onnxruntime and the
      MiniLM weights directly would cut it hard - but it would also make the training embedder a different
      code path from the serving one, which is the property that makes the comparison valid at all.
- [ ] **Give W&B a local run directory and copy it up at the end.** `--wandb-dir` points at the output
      artifact, which is a gcsfuse mount, and `wandb.Run.save` records a file by symlinking it - gcsfuse has
      no symlinks, so those copies land as zero-byte files. The `.wandb` log itself is intact, so nothing is
      lost and `wandb sync` still works, but `run_pipeline.sh fetch` has to filter `/wandb/` out to avoid
      downloading an empty `results.json`.
- [ ] **Schedule it.** Vertex supports cron schedules for a pipeline. Worth doing when the dataset starts
      changing - re-running a pipeline over an unchanged dataset just re-derives the same artifact, and
      caching already makes that free.
- [ ] **Build the image in CI.** `run_pipeline.sh build` is manual. A GitHub Actions job using
      `cloudbuild.yaml` and Workload Identity Federation would keep the image in step with `main` - it needs
      a federated identity pool set up on the project first.
- [ ] **Give the pipeline its own service account.** Steps run as the Compute Engine default service
      account, which carries `roles/editor`. A dedicated account with `roles/aiplatform.user` and object
      access to one bucket would be least privilege; `pipeline.py --service-account` already accepts one.

## Housekeeping

- [ ] `model-training` depends on `fastapi`, `pydantic` and `rank-bm25` only so that importing the rule
      guard works (`app.py` imports `retrieval.py`). Extracting `scope()` into a dependency-free module
      would remove three dependencies from a training image — but it touches production code, so it was left
      alone here.
- [ ] The embedding cache keys on dataset content, not on the embedding model version. Changing the MiniLM
      pin would silently reuse stale vectors. Add the model name to the cache key.
