"""Disease config packs and the extractor that reads them (no LLM, no database)."""
from datetime import datetime, timedelta, timezone

from app import conditions
from app.agent.extract import extract_rules

REF = datetime(2026, 9, 3, 6, 45, tzinfo=timezone(timedelta(hours=-4)))


def test_every_pack_is_well_formed():
    for code, p in conditions.packs().items():
        assert p["event_types"], code
        for t in p["event_types"]:
            assert t["type"] and len(t["label"]) == 2 and t["attributes"] and isinstance(t["priority"], int), (code, t)


def test_types_are_common_plus_the_pets_packs():
    ckd = [t["type"] for t in conditions.event_types([{"code": "FCKD"}])]
    assert "fluid_therapy" in ckd and "vocalization" not in ckd and ckd[-1] == "other"
    both = [t["type"] for t in conditions.event_types([{"code": "FHTN"}, {"code": "FCKD"}])]
    assert {"blood_pressure", "vision_change", "fluid_therapy"} <= set(both)
    assert [t["type"] for t in conditions.event_types([{"code": "NOPE"}])] == \
        [t["type"] for t in conditions.event_types([])]                      # unknown code -> common only


def test_ckd_keyword_order_is_the_original_extractors():
    order = [t["type"] for t in conditions.event_types([{"code": "FCKD"}]) if t.get("keywords")][:9]
    assert order == ["vomiting", "fluid_therapy", "weight", "water_intake", "urination", "appetite", "stool",
                     "medication", "lab_result"]


def test_labels_and_sections():
    assert conditions.label("fluid_therapy", 1) == "1 sub-Q fluid session"
    assert conditions.label("vomiting", 2) == "2 vomiting episodes"
    assert conditions.label("seizure", 3) == "3 seizure notes"
    assert conditions.section("blood_pressure") == "Blood pressure"


def test_keyword_fallback_finds_a_disease_specific_type():
    x = extract_rules("He was yowling at like three a.m. for twenty minutes.", REF, conditions=[{"code": "FHT"}])
    assert [c["event_type"] for c in x["candidates"]] == ["vocalization"]
    assert extract_rules("He was yowling at three a.m.", REF, conditions=[{"code": "FCKD"}])["candidates"] == []


def test_extraction_prompt_lists_only_the_pets_types():
    prompt = conditions.prompt_types([{"code": "FHT"}])
    assert "vocalization:" in prompt and "fluid_therapy:" not in prompt
