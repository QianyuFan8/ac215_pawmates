"""Record & Reconcile agent, no database:  cd src/api-service && uv run pytest"""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agent import timeparse
from app.agent.extract import extract_rules

REF = datetime(2025, 9, 25, 9, 30, tzinfo=timezone(timedelta(hours=-4)))   # a Thursday morning
CASE = Path(__file__).resolve().parents[3] / "data" / "observations" / "case01"


def test_relative_times_resolve_against_submission_time():
    start, _, certainty, _ = timeparse.resolve("she threw up yesterday", REF)
    assert start.date() == (REF - timedelta(days=1)).date() and certainty == "day"
    assert timeparse.resolve("she vomited the other day", REF)[2] == "ambiguous"
    assert timeparse.resolve("she seems fine", REF) is None


def test_question_is_routed_to_query_not_event():
    out = extract_rules("How many times did she vomit this week?", REF)
    assert out["is_question"] and out["candidates"] == []
    assert out["query"]["intent"] == "count_and_last"


def test_observation_becomes_candidate_event():
    out = extract_rules("She vomited once this morning.", REF)
    assert not out["is_question"]
    assert [c["event_type"] for c in out["candidates"]] == ["vomiting"]


def test_gold_case_regression(capsys):
    import evaluate_case
    evaluate_case.main(str(CASE))
    m = re.search(r"Decision accuracy: (\d+)/(\d+)\s+Final timeline events matched: (\d+)/(\d+)", capsys.readouterr().out)
    assert m and m[1] == m[2] and m[3] == m[4]


def test_two_facts_in_one_note_do_not_conflict_with_each_other(monkeypatch):
    """Gemini split "She finished her whole breakfast and most of her dinner" into two appetite candidates on the
    same day; the second must not be reconciled against the event the first one just created (seen on Cloud Run)."""
    import evaluate_case
    from app.agent import pipeline

    def two_meals(text, ref, **kw):
        day = {"occurred_start": "2026-09-30T00:00:00-04:00", "occurred_end": "2026-09-30T23:59:00-04:00",
               "time_certainty": "day", "time_text": "today", "quote": text}
        return {"is_question": False, "cues": {}, "candidates": [
            {**day, "event_type": "appetite", "attributes": {"meal": "breakfast", "fraction_eaten": 1.0}},
            {**day, "event_type": "appetite", "attributes": {"meal": "dinner", "fraction_eaten": 0.8}}]}

    monkeypatch.setattr(pipeline.ex, "extract", two_meals)
    store = evaluate_case.MemStore([])
    store.pet_conditions = []
    res = pipeline.process_message(store, {"message_id": "m11", "pet_id": "p_mimi", "reply_to": None,
                                           "transcript": "She finished her whole breakfast and most of her dinner.",
                                           "submitted_at": datetime(2026, 9, 30, 18, 45, tzinfo=timezone(timedelta(hours=-4)))},
                                   auto_confirm=True)
    assert [i["decision"] for i in res["items"]] == ["new", "new"] and res["status"] == "done"
    assert not store.pending
