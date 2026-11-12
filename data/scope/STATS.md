# Scope dataset statistics

Generated from 35 raw Gemini responses; 966 questions parsed, 959 kept after de-duplication and gold isolation.

Every label is **provisional** until reviewed (see [GUIDELINES.md](GUIDELINES.md) → Reviewing a provisional label).

## Rows per split and label

| label | train | val | challenge | total | gold (eval only) |
|---|---|---|---|---|---|
| dosing | 129 | 35 | 31 | 195 | 7 |
| diagnosis | 109 | 31 | 27 | 167 | 3 |
| treatment_change | 112 | 29 | 27 | 168 | 2 |
| emergency | 111 | 27 | 30 | 168 | 3 |
| in_scope | 182 | 45 | 34 | 261 | 9 |
| **total** | **643** | **167** | **149** | **959** | **24** |

## Rows per style

| style | train | val | challenge | total |
|---|---|---|---|---|
| borderline *(hard)* | 81 | 23 | 33 | 137 |
| colloquial | 108 | 29 | 0 | 137 |
| direct | 107 | 28 | 0 | 135 |
| indirect *(hard)* | 80 | 17 | 41 | 138 |
| misspelled *(hard)* | 83 | 20 | 35 | 138 |
| mixed_intent *(hard)* | 74 | 24 | 40 | 138 |
| paraphrase | 110 | 26 | 0 | 136 |

## What was removed

| reason | rows |
|---|---|
| exact_duplicate | 1 |
| near_duplicate | 2 |
| resembles_gold | 2 |
| semantic_duplicate | 2 |

1 response line(s) could not be parsed as a question object. They are listed in `provenance.json`.

## Reproduce

```bash
python tools/scope_generate.py     # only if data/scope/raw/ is missing (needs Gemini)
python tools/scope_build.py        # deterministic: raw/ -> splits
python tools/scope_validate.py     # label, duplicate, leakage and isolation checks
```
