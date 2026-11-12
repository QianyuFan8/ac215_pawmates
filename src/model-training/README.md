# model-training

Trains the **scope classifier**: a multinomial logistic regression over `all-MiniLM-L6-v2` sentence
embeddings, which decides whether a question may be answered from the care library or must be refused.

It does not change the production guard. `src/rag-service/app.py::scope()` is still the rules, and this
service only produces a model and the numbers to judge it by. Wiring it in is a separate decision.

| | |
|---|---|
| `train.py` | embed → fit → sweep on `val` → compare the three guards → save the model, metrics and a W&B run |
| `scope_model.py` | the model format: classes, coefficients, intercepts as JSON. No pickle. |
| `trained/` | the committed result of the run in [RESULTS.md](RESULTS.md) |

## Run it

```bash
cd src/model-training
uv run python train.py                 # needs WANDB_API_KEY, or:
WANDB_MODE=offline uv run python train.py
uv run python train.py --no-wandb      # no tracking at all
```

First run embeds 810 questions (~50 s) and caches them in `artifacts/scope-classifier/emb_*.npz`; later runs
reuse the cache unless the dataset changes.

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
uv run pytest        # format round-trip, metric definitions, hybrid logic, governance guard
```
