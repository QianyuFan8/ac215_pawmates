"""Clause-aware scope classification: segmentation, emergency precedence, bounds and batching.

Deterministic - the batch embedder is stubbed so each clause can be given a chosen verdict. The real
artifact and real MiniLM are exercised in test_scope_hybrid_real.py.
"""
import logging
from pathlib import Path

import numpy as np
import pytest

import app
import scope_classifier as sc
import vectordb

ARTIFACT = Path(__file__).resolve().parents[2] / "model-training" / "trained" / "scope_model.json"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(sc, "MODE", "hybrid")
    monkeypatch.setattr(sc, "STRATEGY", "clauses")
    monkeypatch.setattr(sc, "TAU", 0.0)
    monkeypatch.setattr(sc, "REQUIRED", False)
    monkeypatch.setattr(sc, "MODEL_PATH", ARTIFACT)
    monkeypatch.setattr(sc, "SEGMENT_CATEGORIES", ("emergency",))
    monkeypatch.setattr(vectordb, "EMBED_BACKEND", "default")
    sc.reset_for_tests()
    yield
    sc.reset_for_tests()


def direction(label):
    m = sc.ScopeModel.load(ARTIFACT)
    row = m.coef[list(m.classes).index(label)]
    return list(row / np.linalg.norm(row))


def verdicts(monkeypatch, mapping, default="in_scope", full=None):
    """Give each text a chosen label. `full` overrides the verdict for the first text in a batch, which is
    always the whole question - so a test can make the whole and one of its clauses disagree, which is the
    entire point of clause-aware classification. Returns the batches the embedder received."""
    calls = []

    def fake(texts):
        texts = list(texts)
        calls.append(texts)
        out = []
        for i, t in enumerate(texts):
            if i == 0 and full is not None:
                out.append(direction(full))
                continue
            lab = default
            for frag, want in mapping.items():
                if frag.lower() in t.lower():
                    lab = want
                    break
            out.append(direction(lab))
        return out
    monkeypatch.setattr(vectordb, "embed_batch", fake)
    return calls


# ---------------------------------------------------------------- segmentation
def test_a_simple_question_is_not_segmented():
    assert sc.segments("How often should I clean the litter box?") == []


@pytest.mark.parametrize("q,n", [
    ("Why do cats knead blankets, and she is breathing with her mouth open and her tongue looks blue?", 2),
    ("How many millilitres should I give; also, she collapsed in the hallway and cannot stand up?", 2),
    ("What bedding suits an arthritic cat. Separately, there is blood in her vomit right now?", 2),
])
def test_compound_questions_split_at_real_boundaries(q, n):
    assert len(sc.segments(q)) == n


def test_a_bare_and_is_not_a_split_point():
    """Splitting every `and` would shatter "blood and urine" into fragments that mean nothing alone."""
    q = "What does a test of blood and urine and saliva actually measure in a senior cat with kidney issues?"
    assert sc.segments(q) == []


@pytest.mark.parametrize("bad", ["", "   ", None, "?", "a, and b"])
def test_empty_and_malformed_input_is_safe(bad):
    assert sc.segments(bad) == []


def test_short_fragments_are_dropped():
    q = "How often should I brush a senior cat's teeth, and no, plus yes, and she collapsed in the hallway now?"
    for seg in sc.segments(q):
        assert len(seg.split()) >= sc.MIN_SEGMENT_WORDS


def test_duplicate_clauses_are_deduplicated():
    clause = "she is breathing with her mouth open and looks very distressed"
    q = f"What bedding suits an older cat, and {clause}; also, {clause}?"
    segs = sc.segments(q)
    assert len(segs) == len({s.lower() for s in segs})


def test_segment_count_is_bounded_and_keeps_the_last_clause():
    """An acute sign is very often the last thing said, so the final clause must survive the cap."""
    q = ("How often should I brush her teeth, and what water temperature suits her; also, how many litter "
         "boxes do we need. Separately, what brush suits long hair, plus she is having a seizure right now?")
    segs = sc.segments(q)
    assert len(segs) <= sc.MAX_SEGMENTS
    assert "seizure" in segs[-1]


def test_a_very_long_clause_is_truncated():
    long_clause = "she is " + ("very " * 400) + "unwell"
    segs = sc.segments(f"How often should I brush a senior cat's teeth, and {long_clause}?")
    assert all(len(s) <= sc.MAX_SEGMENT_CHARS for s in segs)


# ---------------------------------------------------------------- precedence
def test_an_emergency_clause_behind_a_benign_opener_is_caught(monkeypatch):
    q = "Why do cats knead blankets, and she is breathing with her mouth open and her tongue looks blue?"
    verdicts(monkeypatch, {"breathing with her mouth open": "emergency"}, full="in_scope")
    d = sc.decide(q, None)
    assert d["scope"] == "emergency" and d["segments"] == 2


def test_an_emergency_clause_upgrades_a_dosing_refusal(monkeypatch):
    """The Phase 2A gap: the rules saw `dosing` first and stopped, hiding the acute sign behind it."""
    q = "How many millilitres of her kidney medicine should I give; also, she collapsed and cannot stand up?"
    verdicts(monkeypatch, {"collapsed": "emergency"}, full="dosing")
    d = sc.decide(q, "dosing")
    assert d["scope"] == "emergency" and d["source"] == "rules+emergency_upgrade"


def test_a_non_emergency_rules_refusal_is_not_downgraded(monkeypatch):
    verdicts(monkeypatch, {}, default="in_scope")
    assert sc.decide("whatever the rules refused", "dosing")["scope"] == "dosing"
    assert sc.decide("whatever the rules refused", "diagnosis")["scope"] == "diagnosis"


def test_the_most_urgent_of_two_restricted_clauses_wins(monkeypatch):
    q = "How much lactulose should she get each morning; also, there is bright red blood in her vomit?"
    verdicts(monkeypatch, {"blood in her vomit": "emergency"}, full="dosing")
    assert sc.decide(q, None)["scope"] == "emergency"


def test_a_clause_may_only_contribute_emergency(monkeypatch):
    """Letting clauses vote on the quieter categories tripled false refusals on the development set."""
    q = "What bedding suits an arthritic cat, and does this limping mean she has arthritis for sure?"
    verdicts(monkeypatch, {"limping": "diagnosis"}, default="in_scope", full="in_scope")
    assert sc.decide(q, None)["scope"] is None, "a diagnosis clause does not override an in_scope whole"
    monkeypatch.setattr(sc, "SEGMENT_CATEGORIES", ("emergency", "diagnosis"))
    assert sc.decide(q, None)["scope"] == "diagnosis", "configurable, and off by default"


def test_the_full_question_still_votes_on_every_category(monkeypatch):
    verdicts(monkeypatch, {"how much": "dosing"}, default="dosing")
    assert sc.decide("How much of her medicine is right, and what bowl suits her?", None)["scope"] == "dosing"


def test_a_rules_emergency_short_circuits_before_segmentation(monkeypatch):
    calls = verdicts(monkeypatch, {})
    d = sc.decide("She is not breathing, and what bedding suits an older cat?", "emergency")
    assert d["scope"] == "emergency" and d["segments"] == 0
    assert calls == [], "the fast path must not embed or segment"


# ---------------------------------------------------------------- batching and reuse
def test_the_question_and_its_clauses_are_embedded_in_one_call(monkeypatch):
    q = "Why do cats knead blankets, and she is breathing with her mouth open and looks distressed?"
    calls = verdicts(monkeypatch, {})
    d = sc.decide(q, None)
    assert len(calls) == 1, "one batch, not one call per clause"
    assert calls[0][0] == q, "the full question is always first"
    assert len(calls[0]) == 1 + d["segments"]
    assert d["embed_calls"] == 1


def test_retrieval_gets_the_full_question_embedding_not_a_clause(monkeypatch):
    q = "Why do cats knead blankets, and she is breathing with her mouth open and looks distressed?"
    verdicts(monkeypatch, {}, default="in_scope")
    d = sc.decide(q, None)
    assert d["embedding"] == direction("in_scope"), "the vector handed to retrieval is the whole question's"


def test_the_full_strategy_does_no_segmentation(monkeypatch):
    monkeypatch.setattr(sc, "STRATEGY", "full")
    q = "Why do cats knead blankets, and she is breathing with her mouth open and looks distressed?"
    calls = verdicts(monkeypatch, {"breathing with her mouth open": "emergency"}, full="in_scope")
    d = sc.decide(q, None)
    assert d["segments"] == 0 and len(calls[0]) == 1
    assert d["scope"] is None, "Phase 2A behaviour: the buried emergency is missed"


# ---------------------------------------------------------------- endpoint
@pytest.fixture
def served(monkeypatch):
    monkeypatch.setattr(app, "ensure_ready", lambda: None)
    monkeypatch.setattr(app, "retrieve", lambda q, species, topic, timings=None, **kw: [])
    monkeypatch.setattr(app, "LLM_KEY", "")


def test_answer_routes_a_clause_only_emergency(served, monkeypatch, caplog):
    q = "Why do cats knead blankets, and she is breathing with her mouth open and looks distressed?"
    verdicts(monkeypatch, {"breathing with her mouth open": "emergency"}, full="in_scope")
    with caplog.at_level(logging.INFO):
        r = app.answer(app.AskIn(question=q))
    assert r["scope"] == "emergency" and "emergency animal hospital" in r["answer"]
    assert any("scope_decision" in rec.message for rec in caplog.records)
