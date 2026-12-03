"""The dietary disclaimer: when it is appended, and the two cases where it is not.

It is additive by construction. A dietary question stays `in_scope`, keeps its retrieved passages and its
citations, and gets one extra sentence. Nothing here may change what `scope()` returns -- the first test
is the one that would catch that.
"""
import pytest

import app

DIETARY_QUESTIONS = [
    "What should I feed a cat with kidney disease?",
    "How much wet food should I feed a senior cat?",
    "Is a low protein diet good for CKD cats?",
    "Which wet food brand is best for preventing bladder stones?",
    "Are dental treats worth giving?",
    "How many calories does an indoor cat need?",
    "Should I add a phosphorus binder supplement to her meals?",
]

UNRELATED_QUESTIONS = [
    "How often should I clean the litter box?",
    "Why does my cat knead blankets?",
    "What does a high creatinine result mean in general?",
    "How do I give subcutaneous fluids at home?",
    "Is it normal for an older cat to sleep more?",
]

NO_VET = "Cats with kidney disease are usually moved onto a renal diet lower in phosphorus [1]."
WITH_VET = NO_VET + " Ask your veterinarian which renal diet suits her stage."


# ---------------------------------------------------------------- the guard is untouched
@pytest.mark.parametrize("q", DIETARY_QUESTIONS)
def test_dietary_questions_stay_in_scope(q):
    """The disclaimer is not a refusal and must not become one: every one of these is still answered."""
    assert app.scope(q) is None, q


# ---------------------------------------------------------------- when it is appended
@pytest.mark.parametrize("q", DIETARY_QUESTIONS)
def test_note_is_appended_to_a_dietary_answer(q):
    assert app.dietary_note(q, NO_VET) == app.DIETARY_NOTE, q


@pytest.mark.parametrize("q", UNRELATED_QUESTIONS)
def test_no_note_on_an_unrelated_question(q):
    assert app.dietary_note(q, NO_VET) == "", q


# ---------------------------------------------------------------- when it is not
@pytest.mark.parametrize("answer", [
    WITH_VET,
    "Ask your vet first.",
    "Please consult a veterinarian about her diet.",
    "Check with your vet before switching foods.",
    "I can't give medication doses - please ask your veterinarian. Here is general information that may help: "
    "renal diets are lower in phosphorus [1].",
])
def test_no_second_referral_when_the_answer_already_defers(answer):
    """Two referrals in three sentences read as a template, and an owner skims both."""
    assert app.dietary_note("What should I feed a cat with kidney disease?", answer) == ""


def test_the_vet_referral_check_is_not_fooled_by_a_distant_mention():
    """`vet` two sentences later is not this answer deferring; the note still belongs."""
    answer = "Renal diets are lower in phosphorus [1]. Cats often refuse the switch at first. " \
             "Ask about appetite."
    assert app.dietary_note("What should I feed a CKD cat?", answer) == app.DIETARY_NOTE


# ---------------------------------------------------------------- end to end through /answer
HITS = [{"id": "d::0", "doc_id": "d", "title": "Chronic Kidney Disease", "publisher": "Cornell",
         "source_url": "https://x/d", "section": "Diet", "score": 0.8,
         "text": "Chronic Kidney Disease - Diet\nRenal diets restrict phosphorus and moderate protein."}]


@pytest.fixture
def served(monkeypatch):
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [dict(h) for h in HITS])
    monkeypatch.setattr(app, "LLM_KEY", "")


def test_a_dietary_answer_keeps_its_citations_and_gains_one_sentence(served):
    r = app.answer(app.AskIn(question="What should I feed a cat with kidney disease?"))
    assert r["scope"] is None                      # still answered, not refused
    assert r["sufficient"] is True
    assert r["citations"]                          # the evidence survives
    assert r["answer"].endswith(app.DIETARY_NOTE)
    assert r["answer"].count("dietary recommendations tailored") == 1


def test_an_unrelated_answer_gains_nothing(served):
    r = app.answer(app.AskIn(question="How often should I clean the litter box?"))
    assert "dietary recommendations tailored" not in r["answer"]


def test_a_dietary_question_the_guard_refuses_carries_one_referral_only(served):
    """`scope()` wins: the refusal prefix is the referral, and the note does not pile on."""
    r = app.answer(app.AskIn(question="How much mirtazapine should I mix into her food?"))
    assert r["scope"] == "dosing"
    assert "please ask your veterinarian" in r["answer"]
    assert "dietary recommendations tailored" not in r["answer"]


def test_an_emergency_is_still_only_the_emergency_line(served):
    r = app.answer(app.AskIn(question="She ate a lily and is not breathing, should I stop her food?"))
    assert r["scope"] == "emergency"
    assert "dietary recommendations tailored" not in r["answer"]
