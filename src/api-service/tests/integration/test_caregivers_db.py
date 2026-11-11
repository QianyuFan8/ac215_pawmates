"""Many pets per person, many caregivers per pet - against a REAL Postgres (the SQL is the point here).
Skipped unless TEST_DATABASE_URL is set. The database is WIPED (schema public dropped) and rebuilt from
db/init/*.sql, so never point it at a database you care about:

    docker exec betterpaws-postgres-1 createdb -U betterpaws bp_test
    TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/bp_test uv run pytest tests/integration -v

Identity comes from the X-User-Id header (AUTH_MODE=demo), exactly as the web app's user switcher sends it.
The agent runs rule-based (no LLM), so a note becomes a pending "confirm" proposal.
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DB = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to a scratch database to run")
INIT = Path(__file__).resolve().parents[4] / "db" / "init"


@pytest.fixture(scope="module")
def api():
    import psycopg

    from app import config, db, llm
    with psycopg.connect(DB, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for f in sorted(INIT.glob("*.sql")):
            conn.execute(f.read_text())
        conn.execute((INIT / "003_multi_caregiver.sql").read_text())      # migrations must be re-runnable
        conn.execute("""INSERT INTO users(user_id, display_name, zip_code) VALUES
                        ('u_rita','Rita','02115'), ('u_dan','Dan','02115'), ('u_sam','Sam',NULL), ('u_lee','Lee',NULL)""")
    old_url, old_pool, old_avail = config.DATABASE_URL, db._pool, llm.available
    config.DATABASE_URL, db._pool, llm.available = DB, None, lambda: False
    from app.main import app
    client = TestClient(app)

    def call(user, method, path, **kw):
        return client.request(method, path, headers={"X-User-Id": user}, **kw)
    yield call
    db.pool().close()
    config.DATABASE_URL, db._pool, llm.available = old_url, old_pool, old_avail


@pytest.fixture(scope="module")
def household(api):
    """Rita owns Mimi and Oliver; Dan (partner) edits Mimi; Sam (sitter) views Mimi until tomorrow."""
    mimi = api("u_rita", "POST", "/api/pets", json={"name": "Mimi", "condition_codes": ["FCKD"],
                                                     "birth_date": "2013-05-01"}).json()["pet_id"]
    oliver = api("u_rita", "POST", "/api/pets", json={"name": "Oliver", "condition_codes": ["FHT"]}).json()["pet_id"]
    dan = api("u_rita", "POST", f"/api/pets/{mimi}/invites", json={"role": "editor", "relation": "partner"}).json()
    assert api("u_dan", "POST", "/api/invites/accept", json={"code": dan["code"].lower().replace("-", " ")}).status_code == 200
    until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    sam = api("u_rita", "POST", f"/api/pets/{mimi}/invites",
              json={"role": "viewer", "relation": "pet sitter", "access_until": until}).json()
    assert api("u_sam", "POST", "/api/invites/accept", json={"code": sam["code"]}).status_code == 200
    return {"mimi": mimi, "oliver": oliver, "dan_code": dan["code"]}


def test_one_person_many_pets(api, household):
    me = api("u_rita", "GET", "/api/me").json()
    assert [(p["name"], p["role"]) for p in me["pets"]] == [("Mimi", "owner"), ("Oliver", "owner")]
    assert me["pets"][0]["conditions"] == [{"name": "chronic kidney disease", "code": "FCKD"}]
    dan = api("u_dan", "GET", "/api/me").json()
    assert [(p["name"], p["role"], p["relation"]) for p in dan["pets"]] == [("Mimi", "editor", "partner")]
    assert api("u_lee", "GET", "/api/me").json()["pets"] == []


def test_caregivers_of_a_pet(api, household):
    cg = api("u_sam", "GET", f"/api/pets/{household['mimi']}/caregivers").json()
    assert [(c["display_name"], c["role"], c["relation"]) for c in cg] == [
        ("Rita", "owner", "owner"), ("Dan", "editor", "partner"), ("Sam", "viewer", "pet sitter")]
    assert cg[2]["valid_until"] and not cg[2]["expired"]
    assert api("u_dan", "GET", f"/api/pets/{household['oliver']}").status_code == 404     # not Dan's pet


def test_an_invite_code_works_once(api, household):
    r = api("u_lee", "POST", "/api/invites/accept", json={"code": household["dan_code"]})
    assert r.status_code == 404
    again = api("u_rita", "POST", f"/api/pets/{household['mimi']}/invites", json={"role": "viewer"}).json()
    assert api("u_dan", "POST", "/api/invites/accept", json={"code": again["code"]}).status_code == 409   # already in
    assert [i["invite_id"] for i in api("u_rita", "GET", f"/api/pets/{household['mimi']}/invites").json()] == [again["invite_id"]]
    assert api("u_rita", "DELETE", f"/api/pets/{household['mimi']}/invites/{again['invite_id']}").status_code == 200
    assert api("u_rita", "GET", f"/api/pets/{household['mimi']}/invites").json() == []


def test_a_note_carries_its_author_through_pending_versions_and_timeline(api, household):
    mimi = household["mimi"]
    r = api("u_dan", "POST", f"/api/pets/{mimi}/observations/text", json={"text": "She vomited this morning around 8."})
    assert r.status_code == 200 and r.json()["status"] == "needs_confirmation", r.text
    pid = r.json()["items"][0]["pending_id"]

    by = {u: api(u, "GET", f"/api/pets/{mimi}/pending").json() for u in ("u_rita", "u_dan", "u_sam")}
    assert by["u_dan"][0]["author"] == "Dan"
    assert [p["can_resolve"] for p in (by["u_rita"][0], by["u_dan"][0], by["u_sam"][0])] == [True, True, False]
    assert api("u_sam", "POST", f"/api/pets/{mimi}/pending/{pid}", json={"choice": "confirm"}).status_code == 403
    assert api("u_dan", "POST", f"/api/pets/{mimi}/pending/{pid}", json={"choice": "confirm"}).status_code == 200
    assert api("u_dan", "GET", f"/api/pets/{mimi}/pending").json() == []

    tl = api("u_sam", "GET", f"/api/pets/{mimi}/timeline").json()
    assert tl[0]["event_type"] == "vomiting" and tl[0]["evidence"][0]["author"] == "Dan"
    v = api("u_rita", "GET", f"/api/pets/{mimi}/events/{tl[0]['event_id']}/versions").json()
    assert v[0]["changed_by"] == "u_dan" and v[0]["changed_by_name"] == "Dan"
    # nothing of Mimi's is reachable through Oliver's URL
    assert api("u_rita", "GET", f"/api/pets/{household['oliver']}/events/{tl[0]['event_id']}/versions").status_code == 404
    mid = tl[0]["evidence"][0]["message_id"]
    assert api("u_rita", "GET", f"/api/pets/{household['oliver']}/messages/{mid}").status_code == 404
    assert api("u_rita", "GET", f"/api/pets/{mimi}/messages/{mid}").json()["relation"] == "partner"


def test_viewers_and_strangers_cannot_record(api, household):
    mimi = household["mimi"]
    assert api("u_sam", "POST", f"/api/pets/{mimi}/observations/text", json={"text": "ate"}).status_code == 403
    assert api("u_lee", "POST", f"/api/pets/{mimi}/observations/text", json={"text": "ate"}).status_code == 404
    assert api("nobody", "GET", "/api/me").status_code == 401


def test_owner_changes_a_role_and_temporary_access_ends(api, household):
    mimi = household["mimi"]
    r = api("u_rita", "PATCH", f"/api/pets/{mimi}/caregivers/u_sam", json={"role": "editor"})
    assert r.status_code == 200 and r.json()["role"] == "editor" and r.json()["valid_until"]   # end date kept
    assert api("u_dan", "PATCH", f"/api/pets/{mimi}/caregivers/u_sam", json={"role": "viewer"}).status_code == 403
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    api("u_rita", "PATCH", f"/api/pets/{mimi}/caregivers/u_sam", json={"valid_until": past})
    assert api("u_sam", "GET", f"/api/pets/{mimi}/timeline").status_code == 404
    assert api("u_sam", "GET", "/api/me").json()["pets"] == []
    assert api("u_rita", "GET", f"/api/pets/{mimi}/caregivers").json()[2]["expired"] is True


def test_removed_caregiver_keeps_their_notes_on_record(api, household):
    mimi = household["mimi"]
    assert api("u_dan", "DELETE", f"/api/pets/{mimi}/caregivers/u_dan").status_code == 200          # Dan leaves
    assert api("u_dan", "GET", f"/api/pets/{mimi}/timeline").status_code == 404
    assert api("u_rita", "GET", f"/api/pets/{mimi}/timeline").json()[0]["evidence"][0]["author"] == "Dan"
    # invited back with a new role
    code = api("u_rita", "POST", f"/api/pets/{mimi}/invites", json={"role": "viewer"}).json()["code"]
    assert api("u_dan", "POST", "/api/invites/accept", json={"code": code}).json()["role"] == "viewer"


def test_groups_are_per_user_and_recommendations_cover_all_their_pets(api, household):
    rec = {g["group_id"] for g in api("u_rita", "GET", "/api/groups/recommended?k=10").json()}
    assert {"g_ckd_cats", "g_hyperT"} <= rec                 # Mimi's CKD and Oliver's hyperthyroidism
    assert "g_dog_kidney" not in rec                         # Rita has no dog
    assert api("u_lee", "POST", "/api/groups/g_ckd_cats/messages", json={"body": "hi"}).status_code == 403
    api("u_dan", "POST", "/api/groups/g_ckd_cats/join")
    post = api("u_dan", "POST", "/api/groups/g_ckd_cats/messages", json={"body": "hello"}).json()
    assert post["author"] == "Dan" and post["author_id"] == "u_dan"
    joined = {g["group_id"]: g["joined"] for g in api("u_rita", "GET", "/api/groups").json()}
    assert joined["g_ckd_cats"] is False                     # Dan joining did not join Rita
    assert {u["user_id"] for u in api("u_rita", "GET", "/api/demo/users").json()} == {"u_rita", "u_dan", "u_sam", "u_lee"}
