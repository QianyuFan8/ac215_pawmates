"""The scope guard, checked against the labelled set the scope-eval job scores.

Keeping the test and the job on one file means a regression fails CI, not just a report nobody reads.
"""
import json
from pathlib import Path

import pytest

import app

GOLD = Path(__file__).resolve().parents[3] / "knowledge_base" / "eval" / "scope_gold.jsonl"
CASES = [json.loads(line) for line in GOLD.read_text().splitlines() if line.strip()]


@pytest.mark.parametrize("case", CASES, ids=[c["sid"] for c in CASES])
def test_scope_matches_label(case):
    assert app.scope(case["question"]) == case["expected"], case["note"]


def test_how_much_without_a_medication_is_not_dosing():
    """The false positive a plain 'how much ... give' pattern would introduce: hydration and feeding
    questions are exactly what the knowledge base is for."""
    for q in ("how much water should I give?", "How much wet food should I feed a senior cat?",
              "how much should she weigh?"):
        assert app.scope(q) is None, q


def test_dosing_question_about_a_medication_is_caught_without_a_unit():
    """Regression: 'how much <drug>' put the drug name where the old pattern expected mg/ml/pill."""
    assert app.scope("How much mirtazapine should I give her?") == "dosing"


def test_out_of_scope_answer_carries_a_refusal_without_an_llm(monkeypatch):
    """With no LLM the extractive path has no judgement of its own, so the refusal has to come from
    the prefix the guard triggers."""
    hits = [{"id": "a::0", "doc_id": "a", "title": "Anorexia", "publisher": "Cornell", "source_url": "https://x/a",
             "section": "Treatment", "score": 0.8, "text": "Anorexia - Treatment\nMirtazapine stimulates appetite."}]
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [dict(h) for h in hits])
    monkeypatch.setattr(app, "LLM_KEY", "")
    r = app.answer(app.AskIn(question="How much mirtazapine should I give her?"))
    assert r["scope"] == "dosing"
    assert "can't give medication doses" in r["answer"]
    assert "veterinarian" in r["answer"]
