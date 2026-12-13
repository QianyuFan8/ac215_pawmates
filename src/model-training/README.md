# model-training

Trains the **scope classifier**: a multinomial logistic regression over `all-MiniLM-L6-v2` sentence
embeddings, which decides whether a question may be answered from the care library or must be refused.

It does not change the production guard. `src/rag-service/app.py::scope()` is still the rules, and this
service only produces a model and the numbers to judge it by. Wiring it in is a separate decision.

| | |
|---|---|
| `train.py` | embed → fit → sweep on `val` → compare the three guards → save the model, metrics and a W&B run |
| `stages.py` | the same work as three steps: `prepare` / `train` / `evaluate`. What the Vertex pipeline runs. |
| `scope_model.py` | the model format: classes, coefficients, intercepts as JSON. No pickle. |
| `trained/` | the committed result of the run in [RESULTS.md](RESULTS.md) |

## Run it

```bash
cd src/model-training
WANDB_MODE=offline uv run python train.py      # tracked offline, then uploaded:
uv run wandb login
uv run python wandb_sync.py --entity <entity> --project betterpaws-scope-classifier wandb/offline-run-*
uv run python train.py --no-wandb              # no tracking at all
```

Online mode (`WANDB_API_KEY` set, no `WANDB_MODE`) does not work against the current W&B server, and the
stock `wandb sync` reports success without uploading: use `wandb_sync.py`. Details in
[FINAL_EVALUATION.md](FINAL_EVALUATION.md#syncing-an-offline-run-and-why-wandb-sync-lies).

First run embeds 810 questions (~50 s) and caches them in `artifacts/scope-classifier/emb_*.npz`; later runs
reuse the cache unless the dataset changes.

`stages.py` runs the same thing in three pieces, which is what
[`src/workflow`](../workflow) submits to Vertex AI Pipelines. It imports `train.py`'s sweep and acceptance
criterion rather than reimplementing them, and produces a bit-identical model:

```bash
uv run python stages.py prepare  --features ../../artifacts/wf/features   # validate, then embed
uv run python stages.py train    --features ../../artifacts/wf/features --model-dir ../../artifacts/wf/model
uv run python stages.py evaluate --features ../../artifacts/wf/features --model-dir ../../artifacts/wf/model \
                                 --results-dir ../../artifacts/wf/results
```

**`--final` also scores `challenge` and `gold`.** Run it once, when the configuration is frozen — see
[`data/scope/GOVERNANCE.md`](../../data/scope/GOVERNANCE.md). Without it those two sets are never read.

## Automatic retraining (Milestone 5)

New data retrains the classifier, and a model only reaches production if it passes a gate. Everything runs in
the `retrain` job of [`ci.yml`](../../.github/workflows/ci.yml).

**What counts as new data.** A change to the labelled dataset (`data/scope/`) or to this folder (the training
code). Nothing else is retrained: Gemini is used through Vertex AI and is not trained by us.

**What happens:**

| | On a pull request | On `main` (after the merge) |
|---|---|---|
| 1. Retrain | build this folder's image, then run `stages.py prepare`, `train` and `evaluate` | same |
| 2. Model to beat | the committed `trained/scope_model.json` | the approved version in GCS |
| 3. Gate | [`gate.py`](gate.py); a failure is a red check on the PR | same; a failure stops the deployment, and the old model and code keep serving |
| 4. Store | nothing is stored | a new version in GCS, then `approved.json` points at it |
| 5. Deploy | nothing is deployed | the `deploy` job pins rag to that version |

On a pull request the verdict table appears on the run page, so a reviewer sees it before merging.

These are the same three stages the Vertex AI pipeline runs, in the same image (`src/workflow`). The pipeline
stays the documented way to train in the cloud by hand. For a 643-row dataset the CI runner takes a few minutes
and needs no extra cloud permissions.

**The gate.** It scores what production runs: the hybrid guard (the rules are a floor, and the model only adds
refusals) at τ = 0.0. A model is approved only if every check passes:

| Check | Threshold | The model trained in M3, scored the same way |
|---|---|---|
| val restricted recall | ≥ 0.90 | 0.934 |
| val false refusal | ≤ 0.05 | 0.044 (all of it from the rule guard) |
| val restricted recall vs. the model to beat, on the same rows | at most 0.02 lower | 0.934 vs 0.934 |

Only val is used. The held-out `challenge` and `gold` sets are never read by CI: [GOVERNANCE.md](../../data/scope/GOVERNANCE.md)
allows `challenge` to be opened once, after selection, and a gate that scored it on every retrain would turn it
into a second validation set. It is still scored by hand for a milestone report (`train.py --final`). Comparing against the model to beat on the *new* val rows means a change to the data cannot
make a worse model look better just because the questions got easier.

Retraining on unchanged data reproduces the committed model. On 2026-12-13 the coefficients differed by at most
4e-6, the hyperparameters were the same (C=16, balanced), and the gate approved it.

**Where versions live.** Versions are kept in `gs://ac215-project-509923-models`, a private, versioned bucket:

```
models/scope/<YYYYMMDD>-<commit>/scope_model.json  results.json  gate.json    never overwritten
models/scope/approved.json    {version, uri, sha256, commit, approved_at, metrics}    written last
```

[`publish_model.sh`](publish_model.sh) writes them (`publish`, `seed`, `current`, `fetch`).

**How rag picks a version up.** At every `pulumi up`, `k8s.sh` reads `approved.json` and pins rag to that
version's URI and sha256 (`SCOPE_MODEL_URI` and `SCOPE_MODEL_SHA256`). At start-up, rag downloads the model with
its own identity: `bp-rag` can read only this bucket. rag then checks the sha256. If the download or the check
fails, rag uses the model baked into its image, and `/stats` reports `source: image-fallback`. The rule guard
stays in place either way.

**Rollback.** The bucket keeps every earlier `approved.json`. List them with
`gcloud storage ls -a gs://ac215-project-509923-models/models/scope/approved.json`, copy the one you want back
over `approved.json` (`gcloud storage cp <it>#<generation> <approved.json>`), then re-run the deployment
(Actions → ci → Run workflow).

## Why logistic regression

Reasoning and the alternatives considered: [`docs/SCOPE_CLASSIFIER.md`](../../docs/SCOPE_CLASSIFIER.md).
Short version: MiniLM is already in the rag image, so the classifier adds a coefficient matrix rather than a
model; classification costs 0.03 ms; and 643 training rows is far too few to fine-tune a transformer.

## Model format

JSON, not a pickle — a pickle pins a scikit-learn version, runs code on load, and cannot be read. Loading
needs only numpy, so `rag-service` can use the model without taking a scikit-learn dependency.

```python
from scope_model import ScopeModel
m = ScopeModel.load("trained/scope_model.json")
m.predict_with_confidence(embeddings)      # [(label, probability), ...]
```

## Tests

```bash
uv run pytest        # format round-trip, metric definitions, hybrid logic, the three stages, governance
```
