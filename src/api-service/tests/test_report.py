"""Visit report summary citation check, no database:  cd src/api-service && uv run pytest"""
from datetime import date

from app.report import _check_citations, _fmt_attrs, _sex_text, count_summary, pet_profile, trend_paragraph

VALID = {"m01", "m02", "m03", "m11"}


def test_ids_before_the_period_are_kept():
    text = "Mimi vomited twice [m01][m03]. Her appetite improved [m11]."
    assert _check_citations(text, VALID) == text


def test_ids_after_the_period_stay_with_their_sentence():
    text = "Mimi vomited twice. [m01][m03] Her appetite improved. [m11]"
    assert _check_citations(text, VALID) == "Mimi vomited twice [m01][m03]. Her appetite improved [m11]."


def test_sentence_citing_an_unknown_id_is_dropped():
    text = "Mimi vomited twice [m01]. She had a seizure [m99]. She drank less [m02][m42]."
    assert _check_citations(text, VALID) == "Mimi vomited twice [m01]."


def test_nothing_left_returns_empty_so_the_template_is_used():
    assert _check_citations("Mimi seems fine overall. No changes noted.", VALID) == ""
    assert _check_citations("[m01][m03] [m11]", VALID) == ""     # bare ids are not a summary


def test_pet_profile_names_the_pet_with_sex_and_age():
    pet = {"name": "Mimi", "species": "cat", "breed": "Domestic shorthair", "sex": "female (spayed)",
           "birth_date": date(2013, 5, 1), "conditions": [{"name": "chronic kidney disease"}]}
    line = pet_profile(pet, date(2026, 10, 1))
    assert line == "Pet: Mimi (Domestic shorthair cat, female (spayed), 13 years old)"
    assert "kidney" not in line                     # diagnoses stay out of the summary prompt


def test_pet_profile_with_only_a_name():
    assert pet_profile({"name": "Tom", "species": None}, date(2026, 10, 1)) == "Pet: Tom (pet)"


def test_report_dates_are_caregiver_calendar_days(monkeypatch):
    """8:12 PM in New York is already the next day in UTC; the report must still count it on the caregiver's day."""
    from app import config, report
    calls = []
    monkeypatch.setattr(report, "q", lambda sql, params=(), one=False: calls.append((sql, params)) or ({} if one else []))
    report.collect("p1", date(2026, 6, 30), date(2026, 10, 20))
    sql, params = calls[1]
    assert "AT TIME ZONE %s)::date BETWEEN" in sql
    assert params == ("p1", config.TZ.key, date(2026, 6, 30), date(2026, 10, 20))


def test_appetite_trend_without_amount_is_not_reported_as_zero():
    # m11 "Her appetite is much better today" -> a trend-only event; it used to render as "ate ~0% (meal)"
    assert _fmt_attrs("appetite", {"trend": "better"}) == "trend better"
    assert "0%" not in _fmt_attrs("appetite", {"trend": "better"})


def test_appetite_with_amount_meal_and_trend():
    assert _fmt_attrs("appetite", {"meal": "breakfast", "fraction_eaten": 1.0}) == "ate ~100% (breakfast)"
    assert _fmt_attrs("appetite", {"meal": "dinner", "fraction_eaten": 0.8}) == "ate ~80% (dinner)"
    assert _fmt_attrs("appetite", {"meal": "breakfast", "fraction_eaten": 0.5, "trend": "decreased"}) \
        == "ate ~50% (breakfast); trend decreased"
    assert _fmt_attrs("appetite", {"fraction_eaten": 0.0}) == "ate ~0%"          # a reported 0% stays 0%



MIMI = {"name": "Mimi", "species": "cat", "sex": "female (spayed)", "conditions": [{"code": "FCKD"}]}


def _case(pet, *types):
    return {"pet": pet, "events": [{"event_type": t} for t in types]}


def test_count_summary_counts_what_appears_with_sex_and_period():
    d = _case(MIMI, "vomiting", "appetite", "vomiting", "fluid_therapy", "urination", "appetite", "weight", "water_intake")
    assert count_summary(d, date(2026, 9, 21), date(2026, 10, 1)) == (
        "Mimi, a spayed female cat, had 2 vomiting episodes, 1 sub-Q fluid session, 1 weight check, "
        "1 water-intake note, 1 urination note and 2 appetite notes logged over 11 days (Sep 21 – Oct 1).")


def test_count_summary_uses_each_pets_own_types():
    oliver = {"name": "Oliver", "species": "cat", "sex": "male (neutered)", "conditions": [{"code": "FHT"}]}
    s = count_summary(_case(oliver, "vocalization", "vocalization", "medication"), date(2026, 9, 1), date(2026, 9, 30))
    assert s == "Oliver, a neutered male cat, had 2 night-vocalization notes and 1 medication note logged over 30 days (Sep 1 – Sep 30)."


def test_count_summary_type_no_pack_knows_and_no_sex():
    s = count_summary(_case({"name": "Tom", "species": "cat", "sex": None}, "seizure"), date(2026, 9, 1), date(2026, 9, 1))
    assert s == "Tom had 1 seizure note logged over 1 day (Sep 1 – Sep 1)."


def test_count_summary_with_no_events():
    assert count_summary(_case(MIMI), date(2026, 9, 21), date(2026, 9, 27)).endswith(
        "had no observations logged over 7 days (Sep 21 – Sep 27).")


def test_sex_wording():
    assert _sex_text("male (neutered)") == "neutered male"
    assert _sex_text("Female") == "female"


def test_trend_paragraph_off_without_llm_or_when_disabled(monkeypatch):
    from app import config, llm
    d = _case(MIMI, "vomiting")
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_text", lambda sys, user: "Vomiting was reported only early in the period [m01].")
    assert trend_paragraph(d, "facts", {"m01"}, date(2026, 9, 21), date(2026, 10, 1)) == \
        "Vomiting was reported only early in the period [m01]."
    monkeypatch.setattr(config, "REPORT_SUMMARY", "counts")
    assert trend_paragraph(d, "facts", {"m01"}, date(2026, 9, 21), date(2026, 10, 1)) == ""


def test_trend_paragraph_drops_uncited_sentences(monkeypatch):
    from app import llm
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_text", lambda sys, user: "She is probably fine. Appetite improved later [m99].")
    assert trend_paragraph(_case(MIMI, "appetite"), "facts", {"m01"}, date(2026, 9, 21), date(2026, 10, 1)) == ""


def test_trend_prompt_forbids_repeating_the_list():
    from app.report import SYS
    assert "Do not repeat those" in SYS and "no counts" in SYS


def test_open_items_without_a_question_never_print_none():
    """Only clarify items have a question; confirm and conflict items have NULL there, which printed
    "Unresolved: None". Each open item is still listed, described by what it waits for."""
    from app.report import facts_markdown
    pending = [
        {"kind": "confirm", "question": None, "message_id": "m1",
         "candidate": {"event_type": "appetite", "attributes": {"meal": "breakfast"}}},
        {"kind": "clarify", "question": "How much did she drink?", "message_id": "m2",
         "candidate": {"event_type": "water_intake", "attributes": {}}},
        {"kind": "conflict", "question": None, "message_id": "m3",
         "candidate": {"event_type": "weight", "attributes": {"value": None, "unit": "lb"}}},
        {"kind": "confirm", "question": None, "message_id": "m4", "candidate": {}},
    ]
    md, _ = facts_markdown({"events": [], "pending": pending})
    assert "None" not in md
    assert "- Unresolved: Appetite (breakfast) is waiting for a caregiver to confirm it [m1]" in md
    assert "- Unresolved: How much did she drink? [m2]" in md               # a genuine question is unchanged
    assert "disagrees with an earlier record and needs a decision [m3]" in md
    assert "- Unresolved: An observation is waiting for a caregiver to confirm it [m4]" in md
    assert md.count("- Unresolved:") == 4                                   # nothing hidden
