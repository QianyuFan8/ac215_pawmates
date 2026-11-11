# Longitudinal Pet Observation Dataset

Simulated, single-user voice-note histories for pets with chronic conditions. All people, pets and
events are fictional. One folder per case; every case of a pet stays in the same split.

## Cases

Ten fictional pets, one chronic condition each (Pearl has hypertension and CKD). Each pet, owner, ZIP code, length
(15 days to 2 months) and mix of phenomena is different, and the notes focus on what is specific to the disease.
The event types a case may use come from its pet's condition packs (`src/api-service/app/conditions/`).
"Rule baseline" = decisions the keyword-only extractor gets right (`tools/evaluate_case.py`, no LLM): the rules were
written for CKD, so the other cases are where LLM extraction has to earn its place.

| case | pet | condition(s) | owner, city | days | notes | events | TTS voice | rule baseline |
|---|---|---|---|---|---|---|---|---|
| `case01` | Mimi, Domestic shorthair, female (spayed) | chronic kidney disease (FCKD) | Rita, Boston | 11 | 12 | 8 | af_heart | 13/13 |
| `case02` | Oliver, Domestic longhair, male (neutered) | hyperthyroidism (FHT) | Daniel, New York | 30 | 11 | 8 | am_liam | 7/11 |
| `case03` | Pearl, Siamese, female (spayed) | systemic hypertension (FHTN) + chronic kidney disease (FCKD) | Grace, Chicago | 61 | 15 | 14 | am_michael | 12/17 |
| `case04` | Saffron, Persian, female (intact) | polycystic kidney disease (FPKD) | Priya, Seattle | 15 | 7 | 7 | af_bella | 6/9 |
| `case05` | Bruno, Maine Coon, male (neutered) | osteoarthritis (FOA) | Marisol, Austin | 61 | 14 | 13 | af_nicole | 9/15 |
| `case06` | Biscuit, Domestic shorthair, male (neutered) | chronic constipation (megacolon) (FCON) | Tess, Denver | 30 | 9 | 8 | af_sarah | 7/10 |
| `case07` | Suki, Siamese, female (spayed) | dental disease (FDEN) | Maya, Los Angeles | 15 | 8 | 8 | am_eric | 7/9 |
| `case08` | Bento, Himalayan, male (neutered) | bladder stones (urolithiasis) (FURO) | Marcus, Atlanta | 30 | 11 | 8 | bf_emma | 8/11 |
| `case09` | Clementine, Domestic shorthair, female (spayed) | anemia (FANE) | Nadia, Philadelphia | 31 | 10 | 14 | am_adam | 10/16 |
| `case10` | Zephyr, Bengal, male (intact) | chronic vomiting (suspected inflammatory bowel disease) (FIBD) | Jordan, Portland | 61 | 16 | 16 | af_nova | 12/19 |

Every case has `pet_profile.json`, `messages.jsonl`, the hand-written `gold_spec.json` and the four gold files built
from it, plus one WAV per note in `audio/` and `audio_manifest.jsonl`: 16 kHz mono, Kokoro-82M TTS
(`tools/generate_audio.py`), a different voice per owner so speech-to-text is tested on more than one voice.
Load one into the app with `SEED_CASE=<case>` (case-ingest).

## case01 - Mimi, 13 y, feline CKD (split: dev)

12 voice notes, Sep 21 - Oct 1 2026, ahead of a recheck visit on Oct 2. The owner (Rita) is the only
account; disagreements come from what she relays from her partner.

| id | phenomenon tested | expected decision |
|---|---|---|
| m01 | first report | new E1 (vomiting) |
| m02 | two events in one note | new E2 (appetite), new E3 (urination) |
| m03 | explicit time correction + added detail | correction of E1 (v2) |
| m04 | care action with dose volume | new E4 (sub-Q fluids) |
| m05 | "the other day" | clarify (ask which day / same as E1?) |
| m06 | answer to m05, similar-but-separate | new E5 (vomiting) |
| m07 | measurement + reference to vet weight | new E6 (weight, -5.2 % vs baseline) |
| m08 | repeat of an earlier report | duplicate of E1 |
| m09 | quantity | new E7 (water intake, 2 bowls) |
| m10 | hearsay contradiction, no correction cue | conflict on E7 -> user marks uncertain (v2) |
| m11 | status change on a later day | new E8 (appetite improved) |
| m12 | historical question | query: 2 vomits since Sep 20, last = E5 |

## Files

| file | content |
|---|---|
| `pet_profile.json` | user, pet, condition, vet care plan, baseline weight, scenario window |
| `messages.jsonl` | one row per note: `message_id, submitted_at, modality, audio_file, reply_to, phenomena[], transcript` (gold transcript) |
| `audio/*.wav` | 16 kHz mono PCM16, Kokoro-82M TTS (voice `af_heart`), -45 dB noise floor |
| `audio_manifest.jsonl` | duration, sha256, TTS settings per clip |
| `events_gold.jsonl` | per message: expected candidates, decision, target event, changes / conflicting values |
| `timeline_gold.jsonl` | expected full event timeline **after each message** (versions, evidence, uncertain fields) |
| `clarifications_gold.jsonl` | expected clarification / conflict questions and gold resolution |
| `queries_gold.jsonl` | historical question + gold answer with evidence ids |

Regenerate gold: edit the case's `gold_spec.json`, then `python tools/build_gold.py data/observations/<case>`; check a case: `python tools/validate_case.py data/observations/<case>` - regenerate audio: `python tools/generate_audio.py data/observations/case01 --model-dir <kokoro files>` - evaluate the agent: `python tools/evaluate_case.py`.

## Event schema

`event_type` ∈ vomiting, appetite, urination, water_intake, weight, fluid_therapy, medication, stool, behavior, other.
Time = `occurred_start`, `occurred_end` (ISO 8601 with offset) + `time_certainty` ∈ exact, approx, part_of_day, window, day, ambiguous + `time_text` (the words used).
Attributes per type: vomiting{count, content, amount, context}; appetite{meal, fraction_eaten, food, trend}; urination{clump_count, clump_size, trend}; water_intake{amount_bowls, trend, basis}; weight{value, unit, method, compared_to, change_lb, change_pct}; fluid_therapy{route, volume_ml, tolerance, prescribed}.

## Adding cases

Copy the folder, edit `pet_profile.json` + `messages.jsonl`, write a `build_gold_<case>.py` (or extend the existing one), then generate audio. Vary phrasing, include missing details, ambiguous times, repeats, conflicts and similar-but-separate events (proposal data-quality plan). Two reviewers annotate independently; the third resolves disagreements.
