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


def test_count_summary_reads_the_values_the_two_sex_controls_write():
    def who(sex):
        return count_summary(_case({"name": "Tom", "species": "cat", "sex": sex}, "weight"), date(2026, 9, 1), date(2026, 9, 1)).split(" had")[0]
    assert who("female") == "Tom, a female cat,"                       # status unknown: not called intact
    assert who("intact") == "Tom, an intact cat,"
    assert who("spayed or neutered") == "Tom, a spayed or neutered cat,"
    assert who("male (intact)") == "Tom, an intact male cat,"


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


# ---- numbered citations: one order per report, shared by the API (`citations`) and the PDF ----
from datetime import datetime, timezone  # noqa: E402


def _msg(mid, who="Rita", minute=0, text="note"):
    return {"message_id": mid, "submitted_at": datetime(2026, 12, 12, 14, minute, tzinfo=timezone.utc),
            "modality": "text", "transcript": text, "asr_confidence": None, "author": who, "relation": "owner"}


MSGS = [_msg("msg_a", text="She vomited a hairball"), _msg("msg_b", "Dan", 5, "Vomited again after dinner"),
        _msg("msg_c", minute=9, text="Ate all her breakfast")]


def test_citations_are_numbered_by_first_appearance():
    from app import report
    md = "Summary [msg_b][msg_a].\n- Vomiting [msg_a]\n- Appetite [msg_c]"
    order = report.citation_order(md, MSGS)
    assert order == ["msg_b", "msg_a", "msg_c"]
    assert report.number_citations(md, order) == "Summary [1, 2].\n- Vomiting [2]\n- Appetite [3]"  # same note, same number


def test_repeated_and_adjacent_citations_collapse_into_one_bracket():
    from app import report
    assert report.number_citations("x [msg_b][msg_a][msg_b] y [msg_a][msg_a].", ["msg_a", "msg_b"]) == "x [1, 2] y [1]."


def test_unknown_ids_are_never_numbered_or_shown():
    from app import report
    order = report.citation_order("a [msg_a] b [msg_other]", MSGS)
    assert "msg_other" not in order
    out = report.number_citations("seen [msg_a] and [msg_other].", order)
    assert out == "seen [1] and." and "msg_" not in out


def test_notes_the_text_never_cites_still_get_numbers_for_the_evidence():
    from app import report
    assert report.citation_order("only [msg_c]", MSGS) == ["msg_c", "msg_a", "msg_b"]


def test_evidence_is_numbered_in_citation_order_with_author_time_and_note():
    from app import report
    ev = report.evidence_markdown(MSGS, None, ["msg_b", "msg_a", "msg_c"])
    anchors = [line for line in ev.splitlines() if line.startswith("ANCHOR:")]
    assert [a.split("|")[:2] for a in anchors] == [["ANCHOR:msg_b", "1"], ["ANCHOR:msg_a", "2"], ["ANCHOR:msg_c", "3"]]
    assert "Dan" in anchors[0] and "12 Dec" in anchors[0]             # who wrote it, and when
    assert "> Vomited again after dinner" in ev                        # the caregiver's own words


def test_pdf_numbers_jump_to_their_evidence_entries():
    from app import report
    html = report.number_citations("seen [msg_a][msg_b]", ["msg_a", "msg_b"], link=True)
    assert html == ('seen [<link href="#msg_a" color="#2a7f62">1</link>, '
                    '<link href="#msg_b" color="#2a7f62">2</link>]')
    assert report.render_pdf("# r\n- seen [msg_a][msg_b]", MSGS[:2], None, ["msg_a", "msg_b"]).startswith(b"%PDF")


def test_the_app_and_the_pdf_get_one_and_the_same_numbering(monkeypatch):
    """build() returns `citations` to the app and renders the PDF from that very list."""
    from app import config, report
    pending = [{"kind": "confirm", "question": None, "message_id": "msg_b",
                "candidate": {"event_type": "vomiting", "attributes": {}}},
               {"kind": "clarify", "question": "When was it?", "message_id": "msg_a", "candidate": {}}]
    monkeypatch.setattr(report, "collect", lambda *a: {
        "pet": {"name": "Mimi", "sex": None, "species": "cat", "conditions": []}, "events": [], "pending": pending,
        "messages": MSGS[:2], "start": a[1], "end": a[2], "photos": {}})
    seen = {}

    def fake_pdf(md, messages, photos, order):
        seen["order"] = order
        return b"%PDF"
    monkeypatch.setattr(report, "render_pdf", fake_pdf)
    monkeypatch.setattr(report.storage, "put_bytes", lambda *a, **k: None)
    monkeypatch.setattr(report, "q", lambda *a, **k: None)
    monkeypatch.setattr(config, "REPORT_SUMMARY", "counts")
    r = report.build("p_mimi", date(2026, 12, 1), date(2026, 12, 13))
    assert r["citations"] == seen["order"] == ["msg_b", "msg_a"]
    assert "[msg_b]" in r["markdown"]                                   # the ids stay internal, for the evidence links


def test_summary_instructions_separate_recorded_from_actual_health():
    from app import report
    assert "not a day without symptoms" in report.SYS and "never \"she had no vomiting\"" in report.SYS
