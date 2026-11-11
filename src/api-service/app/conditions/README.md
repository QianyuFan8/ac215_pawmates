# Condition packs

Which observations a pet can have, and how the report names them. One JSON file per condition, plus
`common.json` (types every pet has: vomiting, appetite, urination, water intake, weight, stool, medication,
lab result, behavior, diet change, other). A pet gets `common` + every pack whose `code` appears in its
`pets.conditions[].code`, so a cat with hypertension and CKD has both packs.

| File | Code | Its own types |
|---|---|---|
| ckd.json | FCKD | fluid_therapy |
| hyperthyroidism.json | FHT | vocalization, coat_condition |
| hypertension.json | FHTN | blood_pressure, vision_change |
| pkd.json | FPKD | imaging_result |
| osteoarthritis.json | FOA | mobility, grooming |
| constipation.json | FCON | straining |
| dental.json | FDEN | oral_signs, eating_difficulty, tooth_brushing |
| urolithiasis.json | FURO | urinary_signs |
| anemia.json | FANE | gum_color |
| chronic_vomiting.json | FIBD | diet_trial |

Each type: `label` [singular, plural] (summary counts), `section` (report heading), `attributes` (key → what to
record; the extraction prompt lists them), `priority` (order the keyword fallback checks types in), optional
`keywords` (regex for the no-LLM fallback) and `example`.

Each pack also has `group_tags`: the support-group tags its pets' caregivers are matched on
(`GET /api/groups/recommended`, Jaccard overlap with `groups.tags`).

Who reads them: `agent/extract.py` (the Gemini prompt's type list and the keyword fallback), `report.py`
(section headings, the summary's counts), `tools/validate_case.py` (a case may only use its pet's types).
Anything that fits no type is recorded as `other` with a free `label`.

**Add a disease:** add `<disease>.json` with a new `code`, give a case's pet that code, write the case
(`data/observations/README.md`), then `python tools/validate_case.py --all` and `uv run pytest` here.
Plain JSON (no YAML) because CI runs `tools/evaluate_case.py` with a bare Python, no packages.
