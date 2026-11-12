"""The Record & Reconcile agent with several caregivers per pet - API + a REAL Postgres, rule-based extraction.
Skipped unless TEST_DATABASE_URL is set; the database is WIPED (see conftest.py):

    TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/bp_test uv run pytest tests/integration -v

Rita owns Mimi and Oliver; Dan (partner) records for Mimi only.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

DB = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to a scratch database to run")


@pytest.fixture(scope="module")
def h(api):
    mimi = api("u_rita", "POST", "/api/pets", json={"name": "Mimi", "condition_codes": ["FCKD"]}).json()["pet_id"]
    oliver = api("u_rita", "POST", "/api/pets", json={"name": "Oliver", "condition_codes": ["FHT"]}).json()["pet_id"]
    code = api("u_rita", "POST", f"/api/pets/{mimi}/invites", json={"role": "editor", "relation": "partner"}).json()["code"]
    assert api("u_dan", "POST", "/api/invites/accept", json={"code": code}).status_code == 200

    class H:
        pass
    x = H()
    x.mimi, x.oliver = mimi, oliver
    x.note = lambda user, text, pet=mimi: api(user, "POST", f"/api/pets/{pet}/observations/text", json={"text": text}).json()
    x.answer = lambda user, pid, choice="confirm", pet=mimi: api(user, "POST", f"/api/pets/{pet}/pending/{pid}",
                                                                 json={"choice": choice})
    x.events = lambda et, pet=mimi: [e for e in api("u_rita", "GET", f"/api/pets/{pet}/timeline?limit=200").json()
                                     if e["event_type"] == et]
    x.pending = lambda user, pet=mimi: api(user, "GET", f"/api/pets/{pet}/pending").json()
    return x


def _only(r):
    assert len(r["items"]) == 1, r
    return r["items"][0]


def test_two_caregivers_one_episode_one_event_with_both_names(h, api):
    first = _only(h.note("u_rita", "She vomited once this morning around 8, white foam."))
    assert h.answer("u_rita", first["pending_id"]).status_code == 200
    second = _only(h.note("u_dan", "Mimi threw up once this morning around 8, white foam."))
    assert second["decision"] == "duplicate"                                   # corroborates, no second event
    [e] = h.events("vomiting")
    assert [x["author"] for x in e["evidence"]] == ["Rita", "Dan"]


def test_correcting_someone_elses_report_waits_for_them(h, api):
    r = h.note("u_dan", "Actually she vomited twice this morning around 8, not once.")
    it = _only(r)
    assert r["status"] == "needs_confirmation" and it["decision"] == "conflict" and it["assignees"] == ["u_rita"]
    assert it["question"].startswith("Rita logged vomiting") and "Dan says 2" in it["question"]
    mine = {p["pending_id"]: p["can_resolve"] for p in h.pending("u_dan")}
    assert mine[it["pending_id"]] is False                                     # Dan cannot accept his own override
    assert h.answer("u_dan", it["pending_id"], "use_new").status_code == 403
    assert {p["pending_id"]: p["can_resolve"] for p in h.pending("u_rita")}[it["pending_id"]] is True
    assert h.answer("u_rita", it["pending_id"], "use_new").status_code == 200
    [e] = h.events("vomiting")
    assert e["attributes"]["count"] == 2
    v = api("u_rita", "GET", f"/api/pets/{h.mimi}/events/{e['event_id']}/versions").json()[-1]
    assert v["change_type"] == "conflict_resolution" and v["changed_by"] == "u_rita"     # Rita applied it ...
    # ... but the count is now Dan's report: Rita changing it again asks Dan
    again = _only(h.note("u_rita", "Actually she vomited three times this morning around 8."))
    assert again["decision"] == "conflict" and again["assignees"] == ["u_dan"]
    assert h.answer("u_dan", again["pending_id"], "mark_uncertain").status_code == 200
    [e] = h.events("vomiting")
    assert e["uncertain_fields"] == ["attributes.count"] and e["attributes"]["count_alternatives"] == [2, 3]


def test_the_report_names_who_reported_and_who_disagrees(h):
    from app import report
    today = datetime.now(report.config.TZ).date()
    md, _ = report.facts_markdown(report.collect(h.mimi, today, today))
    assert "_(reported by Dan and Rita)_" in md
    assert "count is uncertain (conflicting reports from Dan and Rita)" in md
    d = report.collect(h.mimi, today, today)
    assert "Dan (partner) - " in report.evidence_markdown(d["messages"])


def test_a_proposal_confirmed_after_someone_else_logged_it_joins_their_event(h):
    a = _only(h.note("u_rita", "She drank about one bowl of water today."))
    b = _only(h.note("u_dan", "She drank about one bowl of water today."))
    assert a["decision"] == b["decision"] == "new"                             # neither was logged yet
    assert h.answer("u_rita", a["pending_id"]).json()["decision"] == "new"
    res = h.answer("u_dan", b["pending_id"]).json()
    assert res["decision"] == "duplicate" and res["redecided_from"] == "new"
    [e] = h.events("water_intake")
    assert [x["author"] for x in e["evidence"]] == ["Rita", "Dan"]


def test_a_stale_proposal_is_refused_but_can_be_discarded(h):
    p1 = _only(h.note("u_rita", "Actually she drank two bowls of water today."))
    p2 = _only(h.note("u_rita", "Actually she drank three bowls of water today."))
    assert p1["decision"] == p2["decision"] == "correction"                    # her own report: no conflict
    assert h.answer("u_rita", p1["pending_id"]).status_code == 200             # v1 -> v2
    r = h.answer("u_rita", p2["pending_id"])
    assert r.status_code == 409 and "now v2" in r.json()["detail"]
    assert h.answer("u_rita", p2["pending_id"], "discard").status_code == 200
    [e] = h.events("water_intake")
    assert e["attributes"]["amount_bowls"] == 2


def test_simultaneous_answers_apply_once(h):
    """Two caregivers propose the same new episode and both confirm at the same moment; and one proposal is
    confirmed twice at once. The per-pet lock lets exactly one of each through."""
    a = _only(h.note("u_rita", "She drank about two bowls of water yesterday."))
    b = _only(h.note("u_dan", "She drank about two bowls of water yesterday."))
    with ThreadPoolExecutor(4) as pool:
        rs = list(pool.map(lambda args: h.answer(*args), [("u_rita", a["pending_id"]), ("u_dan", b["pending_id"]),
                                                           ("u_rita", a["pending_id"]), ("u_dan", b["pending_id"])]))
    assert sorted(r.status_code for r in rs) == [200, 200, 409, 409]
    assert sorted(r.json()["decision"] for r in rs if r.status_code == 200) == ["duplicate", "new"]
    from app import config
    yday = (datetime.now(config.TZ) - timedelta(days=1)).date().isoformat()
    assert len([e for e in h.events("water_intake") if e["occurred_start"].startswith(yday)]) == 1


def test_a_note_about_another_pet_is_held_until_you_pick_the_pet(h, api):
    r = h.note("u_rita", "Oliver threw up this morning.")
    assert r["status"] == "wrong_pet" and r["other_pet"] == {"pet_id": h.oliver, "name": "Oliver"} and not r["items"]
    assert "Record it for Oliver instead of Mimi?" in r["question"]
    assert api("u_dan", "POST", f"/api/pets/{h.mimi}/messages/{r['message_id']}/process", json={}).status_code == 404
    moved = api("u_rita", "POST", f"/api/pets/{h.mimi}/messages/{r['message_id']}/process",
                json={"to_pet_id": h.oliver}).json()
    assert moved["pet_id"] == h.oliver and moved["status"] == "needs_confirmation"
    assert api("u_rita", "GET", f"/api/pets/{h.oliver}/messages/{r['message_id']}").status_code == 200
    assert api("u_rita", "GET", f"/api/pets/{h.mimi}/messages/{r['message_id']}").status_code == 404
    assert api("u_rita", "POST", f"/api/pets/{h.oliver}/messages/{r['message_id']}/process", json={}).status_code == 409


def test_naming_this_pet_or_a_pet_you_cannot_record_for_is_not_held(h):
    assert h.note("u_rita", "Mimi and Oliver both ate all their breakfast.")["status"] != "wrong_pet"
    assert h.note("u_dan", "Oliver threw up this morning.")["status"] != "wrong_pet"     # Dan has no Oliver
