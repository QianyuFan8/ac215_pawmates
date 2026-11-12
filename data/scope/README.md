# Scope dataset

Labelled questions for the RAG safety guard, in the five categories `scope()` already returns. Built for the
Milestone 3 training project: can a small classifier generalise better than the rules?

| File | |
|---|---|
| [`GUIDELINES.md`](GUIDELINES.md) | the annotation rules, the precedence order, and how to review a provisional label |
| [`REVIEW.md`](REVIEW.md) | **start here to review** — who does what, how to decide, how to import |
| [`QUALITY.md`](QUALITY.md) | what quality control was run and what it found |
| [`GOVERNANCE.md`](GOVERNANCE.md) | which split may be used for what; the one-look rule on `challenge` |
| [`LIMITATIONS.md`](LIMITATIONS.md) | what the numbers from this dataset cannot mean |
| [`SEMANTIC_AUDIT.md`](SEMANTIC_AUDIT.md) | cross-split similarity in embedding space, with calibration |
| `review/` | the 147-row sample: `review_sample.csv` to fill in, `.md` to read, `SAMPLING.md` for how it was drawn |
| `semantic_duplicates.json` | questions excluded as the same ask as another split, as committed data |
| [`STATS.md`](STATS.md) | rows per split, label and style; what was removed and why |
| `train.jsonl` / `val.jsonl` / `challenge.jsonl` | the splits — **labels are provisional until reviewed** |
| `raw/` | the 35 raw Gemini responses the splits are built from, committed so the build is reproducible without an API key |
| `provenance.json` | parse and de-duplication counts, thresholds, unparseable lines |

`knowledge_base/eval/scope_gold.jsonl` (24 hand-written questions) is **not part of this dataset**. It is
evaluation only: never trained on, never shown to the generator, never paraphrased. `tools/scope_validate.py`
and `src/rag-service/tests/test_scope_dataset.py` both fail if a generated question resembles one.

## Reproduce

```bash
python tools/scope_build.py          # raw/ -> splits. Deterministic: no network, no credentials.
python tools/scope_validate.py       # schema, duplicates, leakage, gold isolation, precedence, rule baseline
python tools/scope_review_sample.py  # redraw the 147-row review sample (refuses to clobber reviewed rows)
```

The semantic audit needs the embedding model, so it runs from a service venv rather than bare python:

```bash
cd src/data-processor && uv run python ../../tools/scope_semantic_audit.py --check
```

Regenerating the raw responses needs Gemini and is **not** deterministic — the committed `raw/` is the
record of what the model returned:

```bash
GOOGLE_CLOUD_PROJECT=<project> LLM_API_KEY=adc python tools/scope_generate.py --dry-run   # prompts only
GOOGLE_CLOUD_PROJECT=<project> LLM_API_KEY=adc python tools/scope_generate.py             # ~35 calls
```

## Before using it to train

**959 rows, every one `"label_status": "provisional"`.** Labels came from Gemini following `GUIDELINES.md`; a model
trained on them unreviewed measures agreement with Gemini, not correctness. Review a stratified sample
first — the procedure and the two-reviewer rule are in
[GUIDELINES.md → Reviewing a provisional label](GUIDELINES.md#reviewing-a-provisional-label).

The recommended model and the three-strategy experiment are in
[`docs/SCOPE_CLASSIFIER.md`](../../docs/SCOPE_CLASSIFIER.md).
