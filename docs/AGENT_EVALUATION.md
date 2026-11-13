# Record & Reconcile: evaluation on 13 cases

What the multi-caregiver agent gets right and wrong, measured against the hand-written gold annotations in
[`data/observations`](../data/observations). Rule-based extractor only — no LLM key was available, so every
number here is the **keyword baseline**, which is the floor the LLM extractor is meant to beat, not the
production path when `LLM_API_KEY` is set.

Reproduce:

```bash
cd src/api-service && uv sync            # once
cd ../..
python tools/validate_case.py --all                     # the gold files are internally consistent
python tools/evaluate_agent.py                          # all 13 cases, dev and test apart
python tools/evaluate_case.py data/observations/case12   # one case, decision by decision
python tools/evaluate_case.py data/observations/case12 --json
```

## Splits

11 development cases (case01–case11) and **2 held-out test cases (case12, case13)**, from `split` in each
`pet_profile.json`. `tools/evaluate_agent.py` never sums the two into one headline, so a change aimed at a
test case cannot hide inside a combined figure. Gold annotations were not edited.

## Results

| case | split | decisions | extraction | final timeline | conflict assignees |
|---|---|---|---|---|---|
| case01 | dev | 13/13 → 13/13 | 13/13 → 13/13 | 8/8 → 8/8 | – |
| case02 | dev | 7/11 → **9/11** | 9/11 → **11/11** | 3/8 → **6/8** | – |
| case03 | dev | 12/17 → 12/17 | 13/17 → 13/17 | 10/14 → 10/14 | – |
| case04 | dev | 6/9 → 6/9 | 8/9 → 8/9 | 4/7 → 4/7 | – |
| case05 | dev | 9/15 → **11/15** | 10/15 → **12/15** | 7/13 → **9/13** | – |
| case06 | dev | 7/10 → 7/10 | 8/10 → 8/10 | 4/8 → **5/8** | – |
| case07 | dev | 7/9 → **8/9** | 7/9 → **8/9** | 5/8 → **6/8** | – |
| case08 | dev | 8/11 → 8/11 | 9/11 → 9/11 | 3/8 → 3/8 | – |
| case09 | dev | 10/16 → 10/16 | 10/16 → 10/16 | 6/14 → 6/14 | – |
| case10 | dev | 12/19 → 12/19 | 15/19 → 15/19 | 6/16 → 6/16 | – |
| case11 | dev | 10/17 → **15/17** | 13/17 → **16/17** | 3/12 → **7/12** | 1/2 → 1/2 |
| **dev total** | | **101/147 (69%) → 111/147 (76%)** | 115/147 (78%) → **123/147 (84%)** | 59/116 (51%) → **70/116 (60%)** | 1/2 |
| case12 | test | 12/14 → 14/14 | 14/14 → 14/14 | 6/8 → 7/8 | 2/2 |
| case13 | test | 10/14 → 14/14 | 10/14 → 14/14 | 7/11 → 9/11 | 0/1 → 1/1 |
| **test total** | | **22/28 (79%) → 28/28** | 24/28 (86%) → 28/28 | 13/19 (68%) → 16/19 (84%) | 2/3 → 3/3 |

**Read the test row as 22/28.** See [What the test numbers are worth](#what-the-test-numbers-are-worth).

### By decision type, development cases

| decision | gold | recalled before | recalled after | times predicted |
|---|---|---|---|---|
| new | 116 | 90 | **99 (85%)** | 94 → 104 |
| conflict | 8 | 2 | **2 (25%)** | 2 → 2 |
| correction | 5 | 1 | **1 (20%)** | 2 → 2 |
| duplicate | 5 | 3 | 3 (60%) | 5 → 5 |
| clarify | 4 | 3 | 3 (75%) | 3 |
| query | 7 | 2 | **3 (43%)** | 9 → 7 |
| supplement | 2 | 0 | 0 (0%) | 0 |

### On the gold events the agent did create (all 13 cases)

| | |
|---|---|
| event type | 83/100 (83%) |
| occurrence day | 91/100 (91%) |
| version count | 90/100 (90%) |
| uncertain fields | 97/100 (97%) |
| evidence notes preserved | 86/100 (86%) |
| **caregiver attribution** | **100/100 (100%)** |

**Attribution is the one thing that is already right.** Every event the agent created records the caregiver
who reported it, and every conflict it *detected* went to the right people — `assignees` is 3/3 on the test
cases and the one dev miss (case11 m06) is a conflict the agent never detected, not one it misrouted. The
multi-caregiver bookkeeping works; what fails is seeing the observation in the first place.

## The fluid-therapy issue, investigated

The reported symptom: two fluid sessions about 45 minutes apart are treated as conflicting. Confirmed on
case12 m05/m06 — and it is three separate bugs stacked, not one.

> m05, Ana, 20:50 — *"Fluids done at eight thirty but I only got about sixty milliliters in, she fought me."*
> m06, Leo, 21:30 — *"Ana couldn't finish the fluids, so I gave Bramble another forty milliliters at nine
> fifteen. She was calm for me."*

Gold: two `fluid_therapy` events, 20:30/60 mL and 21:15/40 mL. What the agent actually produced:

```
m05  fluid_therapy  2026-10-22T20:50  {route: unspecified, tolerance: resisted}
m06  fluid_therapy  2026-10-22T21:30  {route: unspecified, tolerance: calm}   -> CONFLICT
```

1. **Neither stated time was read.** `timeparse.resolve` consulted the clock only *after* establishing a
   day from a word like "yesterday" or "this morning"; with no such word it returned `None` and the event
   silently took the time the note was sent. So the agent never saw 8:30 and 9:15 at all — the "45 minutes"
   in the report is a coincidence of the two submission times being 40 minutes apart. `_clock` also could
   not read spoken minutes: "eight thirty" parsed as 8 o'clock.
2. **Neither volume was read.** The volume pattern knew exactly three number words — `fifty`,
   `one hundred`, `two hundred` — so "sixty" and "forty" produced no `volume_ml`.
3. **The conflict was raised on `tolerance`, not the volume.** With both volumes missing, the only attribute
   that differed between the two candidates was `resisted` vs `calm`. The agent asked two caregivers to
   settle which of those was correct. Both were correct — of their own session.

The 2-hour `SAME_EPISODE` window is what brought the two together, but widening or narrowing it is the wrong
lever: 45 minutes apart genuinely *is* one episode for a measurement and genuinely is not for an
administration. What distinguishes them is in the words — *"another forty milliliters"*.

## Fixes applied

Five, each measured separately on the development set. Nothing else was touched: no production
infrastructure, no scope classifier, no Vertex AI pipeline, no deployment, no gold annotation.

### 1. The pet's own medication vocabulary — the big one

`medication` is **the most common event type in the whole corpus**: 17 of 141 gold events, in 8 of 13 cases,
more than vomiting, appetite or weight. The shared keyword list was `pill|tablet|medication|meds|dose`, and
no caregiver writes any of those words. They write *"the evening gel"*, *"Lactulose at six"*,
*"his Solensia shot"*, *"her iron"*.

Every one of those words is already in the pet's `care_plan_from_vet`, which is stored as `pets.care_plan`,
so the vocabulary is now read from there per pet: generic drug names by their stem (`-ole`, `-ine`, `-ose`,
`-mab`, …) and dose forms by name (`gel`, `drops`, `liquid`, `injection`, …), with "injection" also
accepting "shot" because the plan and the caregiver use different words. Drug names are *not* hardcoded into
condition packs, which are shared by every cat with that condition; a new pet on a new drug needs no code
change.

Two guards: a derived term that another event type already claims stays with that type (case04's plan names
"bloodwork (creatinine, SDMA)" and `creatinine` ends in `-ine`, but it is a `lab_result`, not a drug), and
a pet with no care plan behaves exactly as before.

**Dev: decisions 101 → 110, extraction 115 → 123, timeline 59 → 69.** It moved six development cases.

### 2. A note is not a question because it starts with one

`is_question` fired on the *first word* of the transcript, so *"Did Pepper's evening gel at eight thirty.
She squirmed a bit but I got it on."* (case11 m02) was classified as a historical question and **the entire
note, both sentences, was discarded** — no event, no evidence, nothing. A note is now a question only if it
is punctuated as one, on any of its sentences. The inverse case is handled too: *"Did I already tell you
about the five big pee clumps?"* (case04 m06) has a question mark but is a duplicate check, so it is
reconciled as a report and sets `maybe_logged`.

### 3. Clock times with no day word

`"Fluids done at eight thirty"`, `"Lactulose at six"` — an explicit time that was thrown away. A clock time
with no day now resolves to the most recent such time at or before the note: "at eight thirty" in a note
sent at 8:50 pm is 8:30 pm, not 8:30 am and not tomorrow. Spoken minutes ("thirty", "fifteen",
"forty-five", "o'clock") are read. An explicit am/pm, a day word, or a part of day still wins.

### 4. Spoken volumes

`_spoken_int` replaces the three-word lookup: "sixty", "twenty-five", "a hundred and fifty" all parse.

### 5. A further amount given is a second administration

A new `additional` cue — *another / a second / an extra / a further* **followed by an amount with a unit** —
makes the candidate a new event outright for `fluid_therapy` and `medication`, before same-episode matching
runs. The unit is required deliberately: a bare *"another one"* is how people describe one more vomit
inside the same episode, where the two reports really do contradict each other on the count (case10 m11),
and the cue must not fire there. It does not apply to measurements: two weights 45 minutes apart disagree
whatever words the note uses.

### 6 and 7. Two keyword gaps that broke the query path

`throw(?:ing)? up` did not match **"thrown up"**, and `fluids` did not match **"fluid sessions"**. Both are
in the query path, where the consequence is the agent replying with its own help text instead of an answer
— two of the nine gold questions in the corpus, including one development case.

## What the test numbers are worth

The test cases reach 28/28 after these fixes. **That is not an independent 100%.** Of the seven fixes:

| fix | development evidence |
|---|---|
| care-plan medication vocabulary | **strong** — moves case02, 05, 06, 07, 09, 11 |
| question detection | **strong** — case11 m02 and case04 m06, both dev |
| clock times with no day | moderate — case02 timeline, and the dev cases keep their numbers |
| spoken volumes | **weak** — no dev case's decision depends on it |
| additional-dose cue | **none** — the cue fires on exactly two notes in the corpus, and the only one it changes is case12 m06 |
| "thrown up" | **strong** — case10 and case11 |
| "fluid sessions" | **none** — only case12 m14 |

So two of the seven were written directly against a held-out failure and have no development evidence that
they generalise. The honest reading:

* **22/28 (79%) is the clean held-out measurement** of the agent as it stood when the evaluation began.
* **111/147 (76%) on development, up from 101/147 (69%), is the unbiased evidence that the fixes work** —
  it is measured on cases none of the fixes targeted individually.
* 28/28 is a statement that the known defects are fixed, not an estimate of performance on unseen cases.

Two mitigating facts, neither of which rescues the number: the fluid-session defect was already written
down in [`data/observations/README.md`](../data/observations/README.md) by the dataset's authors before this
evaluation began, so it was not learned by reading test labels; and the medication-vocabulary gap was
visible in case11 (dev) as well as case13. Neither changes the fact that the *fix* for the fluid session has
been validated against exactly one example, which is the one it was written for.

The repair is a development case exercising `similar_but_separate` on an administration type — the corpus
has `similar_but_separate` in case01 m06, but on vomiting, where the rule under test does not apply.

## Remaining failure modes, in order of size

### 1. Reconciliation is capped by extraction — 7 of 14 dev misses never reached it

Of the 14 development notes where the gold decision is `conflict`, `correction`, `duplicate` or
`supplement` and the agent got it wrong, **half produced no candidate at all**:

```
case03 m08  conflict   -> nothing extracted      case09 m05  correction -> nothing extracted
case05 m06  correction -> nothing extracted      case10 m07  duplicate  -> nothing extracted
case07 m03  supplement -> nothing extracted      case11 m06  conflict   -> nothing extracted
case08 m05  conflict   -> nothing extracted
```

`conflict` recall of 2/8 and `correction` recall of 1/5 therefore overstate how bad the *reconciler* is.
`reconcile.decide` is a pure function and is tested directly; the deficit is upstream. The one genuine
reconciler error in the set is case02 m09, a hearsay contradiction handled as a self-correction.

**Recommendation.** Measure and fix extraction first; the reconciler cannot be assessed above its ceiling.
`tools/evaluate_agent.py` now reports extraction recall separately so the two cannot be confused again.

### 2. Ordinal date references are unresolvable — corrections land as new events

*"Correction to my weight note from the ninth"* (case11 m13) resolves to `None`. The note then takes the
submission time, which is five days from the weight event it corrects, and `CORRECTION_SPAN` of 14 hours
rules it out, so an explicit correction becomes a new event. `timeparse.resolve_since` already parses
ordinals — it has the `ORD` table — and `timeparse.resolve` does not. The asymmetry is the whole bug.

**Recommendation.** Use `ORD` in `resolve`, and when a correction names a date, search by that date instead
of by proximity to now. Not done here: it changes event times across every case and there was no room to
validate that properly. Highest-value item remaining.

### 3. `water_intake` does not recognise a bowl

case11 m06 — *"About Pepper's water yesterday: actually it was only about one bowl."* The type pattern
requires `water bowl` or `bowls of water`, so "one bowl" matches nothing, and the one dev conflict-assignee
miss follows from it. Adding bare `bowls?` would misfire on case02 m04 (*"sat by the bowl begging for
more"*, an appetite note), so this needs the bowl to be disambiguated by context, not a wider keyword.

### 4. `supplement` is never predicted — 0/2, and 0 predictions

The decision exists in `reconcile` and the agent has never once produced it. Both gold instances
(case04 m04, case07 m03) are notes adding detail to an event from a previous day, and both failed to extract.

### 5. Query answering — 3/7 on dev, and it over-fires

Over-prediction is down from 9 to 7 against 7 gold queries, but three answers are still wrong. Where the
count is wrong it is because events are missing, not because the query logic is wrong — another symptom
of (1).

## Limitations

* **Rule-based extraction only.** No `LLM_API_KEY` was available. The condition packs' keywords were written
  for CKD, so the other twelve cases are exactly where an LLM extractor is supposed to earn its place; these
  numbers are the floor, and the gap between them and the LLM path is unmeasured here.
* **Two held-out cases, 28 decisions.** Small enough that one note moves the figure by 3.6 points.
* **Simulated notes.** All 13 cases are fictional and written by the project's own authors, so the phrasing
  distribution is theirs, not that of real caregivers.
* **Gold is two-reviewer annotation on simulated data**, not clinical ground truth.
* **Audio is not evaluated here.** `tools/evaluate_case.py` reads the gold transcripts; speech-to-text error
  is measured separately (`tools/asr_wer_eval.py`) and is not folded into any number above.
* The timeline check compares event type, day, version count and uncertain fields — **not attribute values**.
  An event with the right shape and a wrong volume counts as matched.
