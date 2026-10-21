"""Visit report summary citation check, no database:  cd src/api-service && uv run pytest"""
from app.report import _check_citations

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


def test_report_dates_are_caregiver_calendar_days(monkeypatch):
    """8:12 PM in New York is already the next day in UTC; the report must still count it on the caregiver's day."""
    from datetime import date

    from app import config, report
    calls = []
    monkeypatch.setattr(report, "q", lambda sql, params=(), one=False: calls.append((sql, params)) or ({} if one else []))
    report.collect("p1", date(2026, 6, 30), date(2026, 10, 20))
    sql, params = calls[1]
    assert "AT TIME ZONE %s)::date BETWEEN" in sql
    assert params == ("p1", config.TZ.key, date(2026, 6, 30), date(2026, 10, 20))
