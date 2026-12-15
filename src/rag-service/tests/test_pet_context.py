"""The pet record sent with a question: what reaches the prompt, query expansion, the context floor and the
record-only answer. Retrieval and the LLM are stubbed."""
from types import SimpleNamespace as NS

import openai
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app

PET = {"name": "Mimi", "species": "cat", "breed": "DSH", "sex": "female spayed", "age_years": 13,
       "conditions": ["Chronic kidney disease (IRIS stage 2)"],
       "care_plan": ["Renal diet", "Subcutaneous fluids 100 mL every other evening"],
       "observations": [{"date": "2026-09-30", "type": "appetite", "detail": "ate ~90% (breakfast); trend improved"},
                        {"date": "2026-09-29", "type": "fluid_therapy", "detail": "100 mL SQ; tolerance good"},
                        {"date": "2026-09-28", "type": "medication", "detail": "drug: maropitant"}],
       "observations_total": 12, "today": "2026-10-01"}


def _hit(i, score):
    return {"id": f"d{i}::000", "doc_id": f"d{i}", "title": f"Doc {i}", "publisher": "P", "source_url": f"https://x/{i}",
            "section": "S", "score": score, "rerank": 1.0, "text": f"Doc {i} - S\nPassage {i} text about water."}


def _client(monkeypatch, hits, reply="Mimi's record shows she ate 90% on 2026-09-30 [1].", seen=None):
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [dict(h) for h in hits])
    monkeypatch.setattr(app, "LLM_KEY", "static-key")
    monkeypatch.setattr(app, "llm_api_key", lambda: "static-key")

    def create(**k):
        if seen is not None:
            seen["system"], seen["user"] = k["messages"][0]["content"], k["messages"][1]["content"]
        return NS(choices=[NS(message=NS(content=reply))])
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(create=create))))
    return TestClient(app.app)


def test_record_text_lists_profile_plan_and_dated_observations():
    t = app.record_text(app.PetContext(**PET), None)
    assert "Name: Mimi (cat; DSH; female spayed; 13 years old)" in t
    assert "Chronic kidney disease (IRIS stage 2)" in t and "Subcutaneous fluids 100 mL" in t
    assert "(3 of 12 in the record; today is 2026-10-01)" in t and "- 2026-09-30 appetite: ate ~90%" in t


def test_dose_questions_never_see_doses_from_the_record():
    t = app.record_text(app.PetContext(**PET), "dosing")
    assert "100 mL" not in t and "care plan" not in t and "maropitant" not in t
    assert "appetite" in t                                        # the rest of the record is still there


def test_record_without_events_says_so():
    t = app.record_text(app.PetContext(name="Bruno"), None)
    assert "Confirmed observations: none recorded" in t and "none recorded" in t.split("\n")[1]


def test_pet_context_is_bounded():
    with pytest.raises(ValidationError):
        app.PetContext(name="Mimi", observations=[{"type": "appetite"}] * 21)
    with pytest.raises(ValidationError):
        app.PetContext(name="x" * 61)


def test_retrieval_query_adds_the_condition_only_when_the_question_points_at_it():
    pet = app.PetContext(**PET)
    assert app.retrieval_query("What should I watch for given her condition?", pet).endswith("(Chronic kidney disease)")
    assert app.retrieval_query("Is a fountain better than a bowl?", pet) == "Is a fountain better than a bowl?"
    assert app.retrieval_query("given her condition?", None) == "given her condition?"


def test_passages_below_the_gate_still_inform_an_answer_the_gate_lets_through(monkeypatch):
    # the reranker's best passages can sit below MIN_SCORE on cosine; once one passage clears the gate,
    # passages down to CONTEXT_MIN_SCORE are used (the water-fountain question in the Ask eval)
    seen = {}
    hits = [_hit(1, 0.30), _hit(2, 0.36), _hit(3, 0.10)]
    r = _client(monkeypatch, hits, reply="Fountains suit some cats [1].", seen=seen).post(
        "/answer", json={"question": "Is a water fountain better than a bowl?"}).json()
    assert r["sufficient"] and "Passage 1" in seen["user"] and "Passage 2" in seen["user"]
    assert "Passage 3" not in seen["user"]                         # below the context floor
    assert r["personalized"] is False and "PET RECORD" not in seen["user"]


def test_nothing_clears_the_gate_without_a_pet_is_still_insufficient(monkeypatch):
    r = _client(monkeypatch, [_hit(1, 0.30)]).post("/answer", json={"question": "Why is the sky blue?"}).json()
    assert not r["sufficient"] and "doesn't have enough information" in r["answer"] and not r["personalized"]


def test_record_question_with_no_library_match_is_answered_from_the_record_alone(monkeypatch):
    seen = {}
    r = _client(monkeypatch, [_hit(1, 0.20)], seen=seen).post(
        "/answer", json={"question": "How has her appetite been lately?", "pet": PET}).json()
    assert r["personalized"] and not r["sufficient"] and r["citations"] == []
    assert "[1]" not in r["answer"] and "ONLY from the PET RECORD" in seen["system"]
    assert "PET RECORD:" in seen["user"] and "PASSAGES" not in seen["user"]


def test_answer_with_a_pet_sends_the_record_and_reports_personalized(monkeypatch):
    seen = {}
    r = _client(monkeypatch, [_hit(1, 0.6)], seen=seen).post(
        "/answer", json={"question": "How can I help her drink more water?", "pet": PET}).json()
    assert r["sufficient"] and r["personalized"] and "PET RECORD:\nName: Mimi" in seen["user"]
    assert "Mimi's record shows" in r["answer"]


def test_a_refusal_is_said_once_and_mentions_the_record_only_when_there_is_one(monkeypatch):
    seen = {}
    c = _client(monkeypatch, [_hit(1, 0.6)], seen=seen,
                reply="I cannot help with diagnosing your cat's condition. Kidney disease is common in older cats [1].")
    r = c.post("/answer", json={"question": "Does my cat have kidney disease?"}).json()
    assert r["answer"].startswith("I can't diagnose your pet") and "what the record shows" not in seen["system"]
    assert r["answer"].endswith("information that may help: Kidney disease is common in older cats [1].")   # said once
    c.post("/answer", json={"question": "Does Mimi have kidney disease?", "pet": PET})
    assert "what the record shows" in seen["system"]
