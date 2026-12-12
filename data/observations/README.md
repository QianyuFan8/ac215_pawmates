# Longitudinal Pet Observation Dataset

Simulated note histories for pets with chronic conditions: ten single-caregiver voice-note cases (case01-10) and
three cases where several caregivers record for the same pet (case11-13). All people, pets and events are fictional.
One folder per case; every case of a pet stays in the same split.

## Cases

Ten fictional pets, one chronic condition each (Pearl has hypertension and CKD). Each pet, owner, ZIP code, length
(15 days to 2 months) and mix of phenomena is different, and the notes focus on what is specific to the disease.
The event types a case may use come from its pet's condition packs (`src/api-service/app/conditions/`).
"Rule baseline" = decisions the keyword-only extractor gets right (`tools/evaluate_case.py`, no LLM): the rules were
written for CKD, so the other cases are where LLM extraction has to earn its place.

| case | pet | condition(s) | owner, city | days | notes | events | TTS voice | rule baseline |
|---|---|---|---|---|---|---|---|---|
| `case01` | Mimi, Domestic shorthair, female (spayed) | chronic kidney disease (FCKD) | Rita, Boston | 11 | 12 | 8 | af_heart | 13/13 |
| `case02` | Oliver, Domestic longhair, male (neutered) | hyperthyroidism (FHT) | Daniel, New York | 30 | 11 | 8 | am_liam | 9/11 |
| `case03` | Pearl, Siamese, female (spayed) | systemic hypertension (FHTN) + chronic kidney disease (FCKD) | Grace, Chicago | 61 | 15 | 14 | am_michael | 12/17 |
| `case04` | Saffron, Persian, female (intact) | polycystic kidney disease (FPKD) | Priya, Seattle | 15 | 7 | 7 | af_bella | 6/9 |
| `case05` | Bruno, Maine Coon, male (neutered) | osteoarthritis (FOA) | Marisol, Austin | 61 | 14 | 13 | af_nicole | 11/15 |
| `case06` | Biscuit, Domestic shorthair, male (neutered) | chronic constipation (megacolon) (FCON) | Tess, Denver | 30 | 9 | 8 | af_sarah | 7/10 |
| `case07` | Suki, Siamese, female (spayed) | dental disease (FDEN) | Maya, Los Angeles | 15 | 8 | 8 | am_eric | 8/9 |
| `case08` | Bento, Himalayan, male (neutered) | bladder stones (urolithiasis) (FURO) | Marcus, Atlanta | 30 | 11 | 8 | bf_emma | 8/11 |
| `case09` | Clementine, Domestic shorthair, female (spayed) | anemia (FANE) | Nadia, Philadelphia | 31 | 10 | 14 | am_adam | 10/16 |
| `case10` | Zephyr, Bengal, male (intact) | chronic vomiting (suspected inflammatory bowel disease) (FIBD) | Jordan, Portland | 61 | 16 | 16 | af_nova | 12/19 |

### Several caregivers per pet (case11-13)

Typed notes (no audio), each written by one of the pet's caregivers. `pet_profile.json` lists the `caregivers` with
their role (owner / editor / viewer) and relation; a temporary caregiver has `valid_until`; viewers never write.
"Assignees" = conflicts the agent sends to the caregiver who reported the contested value (gold `assignees`).

| case | pet | condition | caregivers (role) | days | notes | events | rule baseline | assignees |
|---|---|---|---|---|---|---|---|---|
| `case11` (dev) | Pepper, Domestic shorthair, female (spayed) | hyperthyroidism (FHT) | Rita (owner), Dan (partner, editor), Sam (pet sitter, editor until Oct 14) - Rita also owns Mimi (case01) | 12 | 14 | 12 | 15/17 | 1/2 |
| `case12` (test) | Bramble, Ragdoll, female (spayed) | chronic kidney disease (FCKD) | Leo (owner), Ana (partner, editor), Mia (daughter, viewer) | 13 | 14 | 8 | 14/14 | 2/2 |
| `case13` (test) | Juniper, Domestic shorthair, female (spayed) | chronic constipation (megacolon) (FCON) | Kenji (owner), Bea (pet sitter, editor until Nov 8), Omar (neighbor, viewer) | 10 | 12 | 11 | 14/14 | 1/1 |

Phenomena (in `messages.jsonl` `phenomena`): `cross_caregiver_duplicate` (a second caregiver reports the same episode:
corroboration, one event, both names in the report), `cross_caregiver_correction` ("actually ..." about a value someone
else reported: a conflict for them, not an overwrite), `cross_caregiver_contradiction` (a different value without a
correction cue), `own_correction` (a caregiver correcting themself: a plain correction), `similar_but_separate`
(case12 m06: one caregiver tops up the fluids the other could not finish - a second session, not a conflict),
`owner_vs_present_caregiver` (case13 m07: the owner's camera view vs the sitter who was there; the sitter keeps her
value), `temporary_caregiver`, `relayed`. A value belongs to whoever stated it last: after Dan's count is accepted,
Rita changing it again would go to Dan.

The rule baseline misses mostly in extraction, and where it extracts the fact, conflicts go to the right caregiver
(attribution is 100% across all 13 cases). Five of the gaps this table used to record have been fixed and the figures
above are the current ones - the baseline reads the pet's own drug from its care plan ("lactulose", "the gel"), no
longer mistakes "Did Pepper's evening gel ..." for a question, reads a clock time with no day word, and treats
case12 m06 (`similar_but_separate`) as a second session rather than a conflict. It still cannot date "from the ninth",
so a correction naming an earlier date becomes a new event. The before-and-after numbers, what each fix was worth and
why the held-out pair should still be read at its pre-fix 22/28 are in
[docs/AGENT_EVALUATION.md](../../docs/AGENT_EVALUATION.md).

Every case has `pet_profile.json`, `messages.jsonl`, the hand-written `gold_spec.json` and the four gold files built
from it, plus one WAV per note in `audio/` and `audio_manifest.jsonl`: 16 kHz mono, Kokoro-82M TTS
(`tools/generate_audio.py`), a different voice per owner so speech-to-text is tested on more than one voice.
Load into the app with `SEED_CASE=<case>` (case-ingest), or several at once: `SEED_CASE=case01+case11` loads Rita's
household - Mimi and Pepper - with Dan and Sam as Pepper's other caregivers; the default, `case01+case11+case12+case13`, adds
Bramble's and Juniper's households. In the database a note's id
is `<message_id>-<case>` (`m03-case11`), since every case numbers its notes from m01.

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
| `pet_profile.json` | user (the owner), optional `caregivers` [{user_id, display_name, role, relation, valid_until?}], pet, condition, vet care plan, baseline weight, scenario window |
| `messages.jsonl` | one row per note: `message_id, user_id` (its author), `submitted_at, modality, audio_file, reply_to, phenomena[], transcript` (gold transcript) |
| `audio/*.wav` | 16 kHz mono PCM16, Kokoro-82M TTS (voice `af_heart`), -45 dB noise floor |
| `audio_manifest.jsonl` | duration, sha256, TTS settings per clip |
| `events_gold.jsonl` | per message: expected candidates, decision, target event, changes / conflicting values |
| `timeline_gold.jsonl` | expected full event timeline **after each message** (versions, evidence, uncertain fields) |
| `clarifications_gold.jsonl` | expected clarification / conflict questions and gold resolution |
| `queries_gold.jsonl` | historical question + gold answer with evidence ids |
| `photos_spec.jsonl` | hand-written, reviewed: one row per photo `{photo_id, message_id (null = profile photo), prompt, shows_pet, captured_offset_min, note}` |
| `photos/*.jpg` | AI-generated (Imagen on Vertex AI, `tools/generate_photos.py`), 1024 px, EXIF `DateTimeOriginal` = the note's time + offset |
| `photos_manifest.jsonl` | per photo: file, capture time, sha256, model, the full prompt, `ai_generated: true` |

Regenerate gold: edit the case's `gold_spec.json`, then `python tools/build_gold.py data/observations/<case>`; check a case: `python tools/validate_case.py data/observations/<case>` - regenerate audio: `python tools/generate_audio.py data/observations/case01 --model-dir <kokoro files>` - evaluate the agent: `python tools/evaluate_case.py` - generate photos: `GCP_PROJECT=<project> uv run --no-project --with google-genai --with pillow python tools/generate_photos.py data/observations/case*` (only missing ones; `--only ph03 --force` to redo one).

Photos are evidence attached to notes, so they change nothing in the gold files: `pet.appearance` keeps the pet
looking the same across its photos, and some photos were taken hours before their note was sent (or show the same
thing from two caregivers, or a scale display that settles a correction) to exercise capture time and corroboration.
Every image is AI-generated and reviewed before it is committed.

## Event schema

`event_type` ∈ vomiting, appetite, urination, water_intake, weight, fluid_therapy, medication, stool, behavior, other.
Time = `occurred_start`, `occurred_end` (ISO 8601 with offset) + `time_certainty` ∈ exact, approx, part_of_day, window, day, ambiguous + `time_text` (the words used).
Attributes per type: vomiting{count, content, amount, context}; appetite{meal, fraction_eaten, food, trend}; urination{clump_count, clump_size, trend}; water_intake{amount_bowls, trend, basis}; weight{value, unit, method, compared_to, change_lb, change_pct}; fluid_therapy{route, volume_ml, tolerance, prescribed}.

## Adding cases

Copy the folder, edit `pet_profile.json` + `messages.jsonl`, write the case's `gold_spec.json`, build the gold files
(`tools/build_gold.py`), then generate audio. For several caregivers add `caregivers` to the profile, give each note
its author's `user_id`, and give each conflict the expected `assignees` (who must settle it; [] = the note's author)
and `resolved_by` (who did, an assignee or the owner) - `tools/validate_case.py` checks all of it. Vary phrasing, include missing details, ambiguous times, repeats, conflicts and similar-but-separate events (proposal data-quality plan). Two reviewers annotate independently; the third resolves disagreements.
