"""Several caregivers, one pet: reconcile.decide with authorship, no database.  cd src/api-service && uv run pytest
The same rules end to end (API + Postgres + concurrency): tests/integration/test_agent_caregivers_db.py."""
from app.agent import reconcile

T = "2026-11-10T08:00:00-05:00"


def vomit(count=1, content="white foam", t=T, created_by="u_rita", fields=None, eid="ev_1"):
    """Rita's event, unless said otherwise; `fields` = later per-field reporters."""
    return {"event_id": eid, "event_type": "vomiting", "occurred_start": t, "occurred_end": None,
            "time_certainty": "approx", "time_text": "around 8", "status": "confirmed",
            "attributes": {"count": count, "content": content},
            "_authors": {"created_by": created_by, "fields": fields or {}, "names": {"u_rita": "Rita", "u_dan": "Dan"}}}


def cand(count=1, content="white foam", t=T):
    return {"event_type": "vomiting", "occurred_start": t, "occurred_end": None, "time_certainty": "approx",
            "time_text": "around 8", "attributes": {"count": count, "content": content}}


CORRECTION = {"correction": True}


def test_correcting_another_caregivers_value_becomes_a_conflict_for_them():
    d = reconcile.decide(cand(count=2), [vomit()], CORRECTION, author="u_dan", author_name="Dan")
    assert d["decision"] == "conflict" and d["assignees"] == ["u_rita"]
    assert d["reason"] == ["corrects_another_caregiver"]
    assert d["conflicting_values"] == {"attributes.count": [1, 2]}
    assert d["question"].startswith("Rita logged vomiting on Nov 10 with count = 1; Dan says 2.")


def test_correcting_your_own_report_is_still_a_correction():
    d = reconcile.decide(cand(count=2), [vomit()], CORRECTION, author="u_rita", author_name="Rita")
    assert d["decision"] == "correction" and d["changes"] == {"attributes.count": [1, 2]}


def test_the_value_belongs_to_whoever_last_stated_it():
    """Dan stated the count (a later version); Rita created the event. Rita correcting the count asks Dan."""
    e = vomit(count=2, fields={"attributes.count": "u_dan"})
    d = reconcile.decide(cand(count=3), [e], CORRECTION, author="u_rita", author_name="Rita")
    assert d["decision"] == "conflict" and d["assignees"] == ["u_dan"]
    assert reconcile.decide(cand(count=3), [e], CORRECTION, author="u_dan")["decision"] == "correction"


def test_filling_in_a_missing_detail_is_not_overriding_anyone():
    e = vomit(content=None)
    d = reconcile.decide(cand(content="bile"), [e], CORRECTION, author="u_dan")
    assert d["decision"] == "correction" and "assignees" not in d


def test_a_contradiction_without_a_correction_cue_is_assigned_to_the_original_reporter():
    d = reconcile.decide(cand(count=3), [vomit()], {}, author="u_dan", author_name="Dan")
    assert d["decision"] == "conflict" and d["assignees"] == ["u_rita"]
    assert d["reason"] == ["contradicts_another_caregiver"] and "Rita logged" in d["question"]


def test_hearsay_keeps_saying_whose_word_it_is():
    d = reconcile.decide(cand(count=3), [vomit()], {"hearsay": True, "reporter": "partner"}, author="u_dan",
                         author_name="Dan")
    assert "Dan's partner says 3" in d["question"]


def test_a_time_correction_names_the_times():
    later = "2026-11-10T09:30:00-05:00"
    d = reconcile.decide(cand(t=later), [vomit()], CORRECTION, author="u_dan", author_name="Dan")
    assert d["decision"] == "conflict" and set(d["conflicting_values"]) == {"occurred_start", "time_text"}
    assert "time = 8:00 AM; Dan says 9:30 AM." in d["question"]          # time_text is not counted as "1 more detail"


def test_the_same_report_from_another_caregiver_corroborates_it():
    assert reconcile.decide(cand(), [vomit()], {}, author="u_dan")["decision"] == "duplicate"


def test_without_authorship_nothing_changes():
    """The offline evaluation (MemStore) has no _authors: the single-caregiver decisions must stay exactly as before."""
    e = vomit()
    del e["_authors"]
    assert reconcile.decide(cand(count=2), [e], CORRECTION, author="u_dan")["decision"] == "correction"
    assert reconcile.decide(cand(count=2), [vomit()], CORRECTION)["decision"] == "correction"     # author unknown


def test_whole_day_reports_on_adjacent_days_are_different_episodes():
    """"2 bowls yesterday" was merged into today's "2 bowls" (the 2 h slack made the two days touch)."""
    def water(day, eid=None):
        e = {"event_type": "water_intake", "occurred_start": f"2026-11-{day}T00:00:00-05:00",
             "occurred_end": f"2026-11-{day}T23:59:00-05:00", "time_certainty": "day", "time_text": "today",
             "attributes": {"amount_bowls": 2}, "status": "confirmed"}
        return {**e, "event_id": eid} if eid else e
    assert reconcile.decide(water(10), [water(11, "ev_today")], {})["decision"] == "new"
    assert reconcile.decide(water(11), [water(11, "ev_today")], {})["decision"] == "duplicate"
