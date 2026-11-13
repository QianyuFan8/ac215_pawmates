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
