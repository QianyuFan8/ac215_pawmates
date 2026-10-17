"""Record & Reconcile agent, no database:  cd src/api-service && uv run pytest"""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agent import timeparse
from app.agent.extract import extract_rules

REF = datetime(2025, 9, 25, 9, 30, tzinfo=timezone(timedelta(hours=-4)))   # a Thursday morning
CASE = Path(__file__).resolve().parents[3] / "data" / "observations" / "fckd_case01"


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
