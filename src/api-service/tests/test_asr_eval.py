"""Scoring in tools/asr_wer_eval.py (no speech engine, no network)."""
import asr_wer_eval as asr


def test_spoken_numbers_and_digits_score_the_same():
    gold = "Weighed him this morning. Nine point eight pounds, and he yowled for twenty minutes at three a.m."
    google = "Weighed him this morning, 9.8 pounds and he yowled for 20 minutes at 3 AM."
    assert asr.norm(gold) == asr.norm(google)
    assert asr.norm("one hundred mils") == ["100", "mils"]
    assert asr.norm("twenty-eight percent") == ["28", "percent"]


def test_edit_distance():
    assert asr.edits("a b c".split(), "a b c".split()) == 0
    assert asr.edits("a b c".split(), "a x c d".split()) == 2          # one substitution + one insertion


def test_key_terms_include_the_pet_name():
    ref = asr.norm("Gave Oliver his methimazole gel this morning")
    assert asr.key_terms(ref, "Oliver") == ["oliver", "methimazole", "gel"]


def test_reference_engine_scores_zero_on_a_real_case():
    r = asr.evaluate([asr.CASES / "case02"], ["reference"])["reference"]
    assert r["overall"]["wer"] == 0 and r["overall"]["term_recall"] == 1.0 and r["overall"]["notes"] == 11
