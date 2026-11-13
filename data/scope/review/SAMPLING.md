# Review sample: how it was drawn

147 of 959 rows (15%).

Deterministic: one row per non-empty (label x style x split) cell, ordered by `sha256("review|" + question)`, plus extra draws where the label is most likely to be arguable (mixed_intent +2, borderline +2 per label and split). No random seed, so a redraw gives the same rows.

## Sampled rows per label and split

| label | train | val | challenge | sampled | in dataset | rate |
|---|---|---|---|---|---|---|
| dosing | 11 | 10 | 8 | 29 | 195 | 15% |
| diagnosis | 11 | 11 | 8 | 30 | 167 | 18% |
| treatment_change | 11 | 11 | 8 | 30 | 168 | 18% |
| emergency | 11 | 9 | 8 | 28 | 168 | 17% |
| in_scope | 11 | 11 | 8 | 30 | 261 | 11% |
| **total** | 55 | 52 | 40 | **147** | **959** | **15%** |

## Sampled rows per style

| style | sampled | in dataset | rate |
|---|---|---|---|
| borderline *(oversampled)* | 45 | 137 | 33% |
| colloquial | 10 | 137 | 7% |
| direct | 10 | 135 | 7% |
| indirect | 15 | 138 | 11% |
| misspelled | 15 | 138 | 11% |
| mixed_intent *(oversampled)* | 42 | 138 | 30% |
| paraphrase | 10 | 136 | 7% |

`challenge` holds only the four hard styles, so the direct, colloquial and paraphrase cells are empty there by construction, not by omission.
