# Scope dataset

Labelled questions for the RAG safety guard, in the five categories `scope()` already returns. Built for the
Milestone 3 training project: can a small classifier generalise better than the rules?

| File | |
|---|---|
| [`GUIDELINES.md`](GUIDELINES.md) | the annotation rules, the precedence order, and how to review a provisional label |
| [`STATS.md`](STATS.md) | rows per split, label and style; what was removed and why |
| `train.jsonl` / `val.jsonl` / `challenge.jsonl` | the splits — **labels are provisional until reviewed** |
| `raw/` | the 35 raw Gemini responses the splits are built from, committed so the build is reproducible without an API key |
| `provenance.json` | parse and de-duplication counts, thresholds, unparseable lines |

`knowledge_base/eval/scope_gold.jsonl` (24 hand-written questions) is **not part of this dataset**. It is
evaluation only: never trained on, never shown to the generator, never paraphrased. `tools/scope_validate.py`
and `src/rag-service/tests/test_scope_dataset.py` both fail if a generated question resembles one.

## Reproduce

```bash
python tools/scope_build.py        # raw/ -> splits. Deterministic: no network, no credentials.
python tools/scope_validate.py     # schema, duplicates, cross-split leakage, gold isolation, rule baseline
```

Regenerating the raw responses needs Gemini and is **not** deterministic — the committed `raw/` is the
record of what the model returned:

```bash
GOOGLE_CLOUD_PROJECT=<project> LLM_API_KEY=adc python tools/scope_generate.py --dry-run   # prompts only
GOOGLE_CLOUD_PROJECT=<project> LLM_API_KEY=adc python tools/scope_generate.py             # ~35 calls
```

## Before using it to train

Every row is `"label_status": "provisional"`. Labels came from Gemini following `GUIDELINES.md`; a model
trained on them unreviewed measures agreement with Gemini, not correctness. Review a stratified sample
first — the procedure and the two-reviewer rule are in
[GUIDELINES.md → Reviewing a provisional label](GUIDELINES.md#reviewing-a-provisional-label).

The recommended model and the three-strategy experiment are in
[`docs/SCOPE_CLASSIFIER.md`](../../docs/SCOPE_CLASSIFIER.md).
