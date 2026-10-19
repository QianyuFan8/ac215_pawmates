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
