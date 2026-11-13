"""Regressions for the extraction and reconciliation bugs the case11-13 evaluation turned up.

Each test names the note it came from. Running the evaluation is the broad check
(`python tools/evaluate_agent.py`); these pin the specific behaviour so a later change has to be deliberate.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.agent import extract, reconcile, timeparse

ROOT = Path(__file__).resolve().parents[3]
EDT = timezone(timedelta(hours=-4))
CDT = timezone(timedelta(hours=-5))


def profile(case: str) -> dict:
    return json.loads((ROOT / "data/observations" / case / "pet_profile.json").read_text())["pet"]


def run(case: str, text: str, at: datetime) -> dict:
    p = profile(case)
    return extract.extract_rules(text, at, conditions=p.get("conditions"),
                                 care_plan=p.get("care_plan_from_vet"))


# --------------------------------------------------------------- the pet's own medication vocabulary
# `medication` is the most common event type in the corpus (17 of 141 gold events) and the shared keywords
# are only pill|tablet|medication|meds|dose. No caregiver writes those words.
def test_the_pets_drug_is_recognised_from_its_care_plan():
    """case11 m02 - Pepper's plan says "Methimazole transdermal gel", the note says "the evening gel"."""
    r = run("case11", "Did Pepper's evening gel at eight thirty. She squirmed a bit but I got it on.",
            datetime(2026, 10, 5, 20, 45, tzinfo=EDT))
    assert [c["event_type"] for c in r["candidates"]] == ["medication"]


def test_a_drug_named_only_in_the_note_is_recognised():
    """case13 m06 - "Lactulose at six" with no dose-form word anywhere in the sentence."""
    r = run("case13", "Lactulose at six, but she spat some of it out.",
            datetime(2026, 11, 3, 19, 10, tzinfo=timezone(timedelta(hours=-6))))
    assert [c["event_type"] for c in r["candidates"]] == ["medication"]


def test_without_a_care_plan_the_shared_keywords_are_unchanged():
    """The vocabulary is additive: a pet whose plan names no drug behaves exactly as before."""
    p = profile("case11")
    r = extract.extract_rules("Did Pepper's evening gel at eight thirty.",
                              datetime(2026, 10, 5, 20, 45, tzinfo=EDT), conditions=p["conditions"])
    assert r["candidates"] == []


def test_care_plan_terms_reads_names_and_dose_forms():
    assert extract.care_plan_terms(["Methimazole transdermal gel to the ear tip twice daily"]) \
        == ["gel", "methimazole"]
    assert "lactulose" in extract.care_plan_terms(["Lactulose oral liquid with dinner every day"])


def test_a_dose_form_covers_the_word_the_caregiver_actually_uses():
    """case05 - the plan says "pain injection", the note says "his Solensia shot"."""
    assert "shots?" in extract.care_plan_terms(["Solensia (frunevetmab) pain injection once a month"])


def test_a_lab_analyte_in_the_care_plan_is_not_a_medication():
    """case04's plan says "bloodwork (creatinine, SDMA)". `creatinine` ends in -ine like a drug, but
    lab_result already claims it, so it must not also open a medication span."""
    p = profile("case04")
    pats = dict(extract._patterns(p["conditions"], p["care_plan_from_vet"]))
    assert "creatinine" not in pats["medication"]


# --------------------------------------------------------------- a note is not a question
def test_a_note_that_opens_with_a_question_word_is_still_a_note():
    """case11 m02 - "Did" is the verb. Matching on the opening word threw the whole note away, both
    sentences of it, and the care action was never recorded."""
    r = run("case11", "Did Pepper's evening gel at eight thirty. She squirmed a bit but I got it on.",
            datetime(2026, 10, 5, 20, 45, tzinfo=EDT))
    assert r["is_question"] is False


def test_a_real_question_is_still_a_question():
    r = run("case11", "How many times has Pepper thrown up since October fifth, and when was the last time?",
            datetime(2026, 10, 14, 9, 0, tzinfo=EDT))
    assert r["is_question"] is True
    assert r["query"]["event_type"] == "vomiting"      # "thrown up", not "throw up"


def test_a_question_mark_on_any_sentence_counts():
    r = run("case11", "How many times has she thrown up since Monday? Filling in the vet form.",
            datetime(2026, 10, 14, 9, 0, tzinfo=EDT))
    assert r["is_question"] is True


def test_did_i_already_tell_you_is_a_duplicate_check_not_a_question():
    """case04 m06 - phrased as a question, but it is a report to reconcile against the history."""
    r = run("case04", "Did I already tell you about the five big pee clumps last Tuesday morning? "
                      "Just making sure that's in there.",
            datetime(2026, 10, 2, 10, 0, tzinfo=EDT))
    assert r["is_question"] is False
    assert r["cues"]["maybe_logged"] is True
    assert [c["event_type"] for c in r["candidates"]] == ["urination"]


def test_a_query_about_fluid_sessions_finds_the_type():
    """case12 m14 - "how many fluid sessions", singular, matched no event type at all and the agent
    answered with its own help text."""
    r = run("case12", "How many fluid sessions has Bramble had since October twentieth?",
            datetime(2026, 11, 1, 9, 0, tzinfo=CDT))
    assert r["is_question"] is True
    assert r["query"]["event_type"] == "fluid_therapy"


# --------------------------------------------------------------- clock times
def test_a_clock_time_with_no_day_word_is_not_dropped():
    """case12 m05 - "Fluids done at eight thirty" used to take the time the note was sent (8:50 pm)."""
    got = timeparse.resolve("fluids done at eight thirty but i only got about sixty milliliters in",
                            datetime(2026, 10, 22, 20, 50, tzinfo=CDT))
    assert got[0] == datetime(2026, 10, 22, 20, 30, tzinfo=CDT)
    assert got[2] == "approx"
    assert got[3] == "at eight thirty"


def test_spoken_minutes_are_read():
    got = timeparse.resolve("i gave bramble another forty milliliters at nine fifteen",
                            datetime(2026, 10, 22, 21, 30, tzinfo=CDT))
    assert got[0] == datetime(2026, 10, 22, 21, 15, tzinfo=CDT)


def test_a_bare_hour_resolves_to_the_most_recent_one():
    """"Lactulose at six" in a note sent at 7:10 pm is six in the evening, not six in the morning."""
    got = timeparse.resolve("lactulose at six, but she spat some of it out.",
                            datetime(2026, 11, 3, 19, 10, tzinfo=timezone(timedelta(hours=-6))))
    assert got[0].hour == 18


def test_a_stated_am_is_not_moved_to_pm():
    got = timeparse.resolve("she threw up at seven am", datetime(2026, 11, 3, 19, 10, tzinfo=EDT))
    assert got[0].hour == 7


def test_a_day_word_with_a_clock_still_wins():
    got = timeparse.resolve("yesterday at eight thirty she ate", datetime(2026, 10, 23, 9, 0, tzinfo=CDT))
    assert got[0] == datetime(2026, 10, 22, 8, 30, tzinfo=CDT)


def test_text_with_neither_a_day_nor_a_clock_is_still_unresolved():
    assert timeparse.resolve("she seems brighter", datetime(2026, 10, 23, 9, 0, tzinfo=CDT)) is None


def test_a_quantity_is_not_mistaken_for_a_clock():
    assert timeparse.resolve("about three bowls", datetime(2026, 10, 23, 9, 0, tzinfo=CDT)) is None


# --------------------------------------------------------------- spoken volumes
@pytest.mark.parametrize("text,expected", [
    ("i only got about sixty milliliters in", 60),
    ("another forty milliliters", 40),
    ("gave her a hundred ml", 100),
    ("two hundred mils", 200),
    ("150 ml", 150),
    ("twenty-five cc", 25),
    ("one hundred and fifty milliliters", 150),
])
def test_a_spoken_volume_is_read(text, expected):
    """Only fifty / one hundred / two hundred were understood; every other amount was silently dropped."""
    assert extract._attrs("fluid_therapy", text)["volume_ml"] == expected


# --------------------------------------------------------------- a second administration, not a conflict
def _fluid(start, volume, tolerance, eid="e1"):
    return {"event_id": eid, "event_type": "fluid_therapy", "status": "confirmed",
            "occurred_start": start, "occurred_end": None, "time_certainty": "approx",
            "attributes": {"route": "subcutaneous", "volume_ml": volume, "tolerance": tolerance}}


FIRST = _fluid("2026-10-22T20:30:00-05:00", 60, "resisted")
SECOND = {"event_type": "fluid_therapy", "occurred_start": "2026-10-22T21:15:00-05:00", "occurred_end": None,
          "time_certainty": "approx", "attributes": {"route": "subcutaneous", "volume_ml": 40, "tolerance": "calm"}}


def test_a_top_up_45_minutes_later_is_a_second_session():
    """case12 m06 - "Ana couldn't finish the fluids, so I gave Bramble another forty milliliters at nine
    fifteen". The 2 h same-episode window pulled the two together and reported the differing volume and
    tolerance to the caregivers as a contradiction."""
    cues = {"additional": True}
    assert reconcile.decide(SECOND, [FIRST], cues)["decision"] == "new"


def test_without_the_cue_the_same_two_events_still_merge():
    """Documents the boundary: the cue is what distinguishes them, not the 45 minutes."""
    assert reconcile.decide(SECOND, [FIRST], {})["decision"] == "conflict"


def test_another_one_is_not_an_additional_dose():
    """case10 m11 - "She cleaned another one up in the hallway" is one more vomit inside the same episode,
    where the two reports genuinely disagree about the count. An amount with a unit is required."""
    assert extract.cues("my roommate says he threw up twice friday night, not once. "
                        "she cleaned another one up in the hallway.")["additional"] is False
    assert extract.cues("i gave bramble another forty milliliters at nine fifteen")["additional"] is True


def test_the_rule_does_not_apply_to_a_measurement():
    """Two weights 45 minutes apart are a disagreement, whatever words the note uses."""
    first = {"event_id": "e1", "event_type": "weight", "status": "confirmed", "time_certainty": "approx",
             "occurred_start": "2026-10-22T20:30:00-05:00", "occurred_end": None,
             "attributes": {"value": 9.1, "unit": "lb"}}
    cand = {"event_type": "weight", "occurred_start": "2026-10-22T21:15:00-05:00", "occurred_end": None,
            "time_certainty": "approx", "attributes": {"value": 8.2, "unit": "lb"}}
    assert reconcile.decide(cand, [first], {"additional": True})["decision"] == "conflict"
