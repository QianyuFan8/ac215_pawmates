# Longitudinal Pet Observation Dataset

Simulated, single-user voice-note histories for pets with chronic conditions. All people, pets and
events are fictional. One folder per case; every case of a pet stays in the same split.

## fckd_case01 - Mimi, 13 y, feline CKD (split: dev)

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

Regenerate gold: `python tools/build_gold_case01.py` - regenerate audio: `python tools/generate_audio.py data/observations/fckd_case01 --model-dir <kokoro files>` - evaluate the agent: `python tools/evaluate_case.py`.

## Event schema

`event_type` ∈ vomiting, appetite, urination, water_intake, weight, fluid_therapy, medication, stool, behavior, other.
Time = `occurred_start`, `occurred_end` (ISO 8601 with offset) + `time_certainty` ∈ exact, approx, part_of_day, window, day, ambiguous + `time_text` (the words used).
Attributes per type: vomiting{count, content, amount, context}; appetite{meal, fraction_eaten, food, trend}; urination{clump_count, clump_size, trend}; water_intake{amount_bowls, trend, basis}; weight{value, unit, method, compared_to, change_lb, change_pct}; fluid_therapy{route, volume_ml, tolerance, prescribed}.

## Adding cases

Copy the folder, edit `pet_profile.json` + `messages.jsonl`, write a `build_gold_<case>.py` (or extend the existing one), then generate audio. Vary phrasing, include missing details, ambiguous times, repeats, conflicts and similar-but-separate events (proposal data-quality plan). Two reviewers annotate independently; the third resolves disagreements.
