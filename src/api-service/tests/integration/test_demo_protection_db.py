"""Shared demo households against a REAL Postgres: the seeded care team and pet profile cannot be changed by
visitors, while recording, inviting and real accounts work as before. Skipped unless TEST_DATABASE_URL is set;
the database is WIPED (see conftest.py)."""
import os

import pytest

DB = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to a scratch database to run")


@pytest.fixture(scope="module")
def demo_house(api):
    """A seeded demo household (owner u_kenji, editor u_bea, viewer u_omar, all is_demo) as the seed job leaves it,
    and a real account's pet (u_rita is not a demo user in these tests) for comparison."""
    from app import db, demo
    with db.pool().connection() as conn:
        conn.execute("""INSERT INTO users(user_id, display_name, is_demo) VALUES
                        ('u_kenji','Kenji',TRUE), ('u_bea','Bea',TRUE), ('u_omar','Omar',TRUE)""")
        conn.execute("""INSERT INTO pets(pet_id, owner_id, name, species, conditions)
                        VALUES ('p_juniper','u_kenji','Juniper','cat','[{"code":"FCKD","name":"chronic kidney disease"}]')""")
        conn.execute("""INSERT INTO pet_caregivers(pet_id, user_id, role, relation, invited_by) VALUES
                        ('p_juniper','u_kenji','owner','owner',NULL), ('p_juniper','u_bea','editor',NULL,'u_kenji'),
                        ('p_juniper','u_omar','viewer',NULL,'u_kenji')""")
    real = api("u_rita", "POST", "/api/pets", json={"name": "Real cat"}).json()["pet_id"]
    seeded = {"p_juniper": {"u_kenji": "owner", "u_bea": "editor", "u_omar": "viewer"},
              real: {"u_rita": "owner"}}          # even listed, a pet owned by a real account is never protected
    old, demo.seeded = demo.seeded, lambda: seeded
    old_enabled, demo.ENABLED = demo.ENABLED, True
    yield {"pet": "p_juniper", "real": real}
    demo.seeded, demo.ENABLED = old, old_enabled


def test_the_app_is_told_what_is_protected(api, demo_house):
    d = api("u_kenji", "GET", f"/api/pets/{demo_house['pet']}").json()
    assert d["protected"] is True and all(c["protected"] for c in d["caregivers"])
    assert api("u_rita", "GET", f"/api/pets/{demo_house['real']}").json()["protected"] is False


def test_seeded_caregivers_cannot_be_removed_changed_or_leave(api, demo_house):
    pet = demo_house["pet"]
    r = api("u_kenji", "DELETE", f"/api/pets/{pet}/caregivers/u_bea")
    assert r.status_code == 403 and "shared demo household" in r.json()["detail"]
    assert api("u_kenji", "PATCH", f"/api/pets/{pet}/caregivers/u_omar", json={"role": "editor"}).status_code == 403
    assert api("u_kenji", "PATCH", f"/api/pets/{pet}/caregivers/u_bea", json={"valid_until": "2027-01-01T00:00:00Z"}).status_code == 403
    assert api("u_bea", "DELETE", f"/api/pets/{pet}/caregivers/u_bea").status_code == 403          # leave
    assert api("u_omar", "DELETE", f"/api/pets/{pet}/caregivers/u_bea").status_code == 403         # viewer: never could
    roles = {c["user_id"]: c["role"] for c in api("u_kenji", "GET", f"/api/pets/{pet}/caregivers").json()}
    assert roles == {"u_kenji": "owner", "u_bea": "editor", "u_omar": "viewer"}


def test_the_seeded_profile_and_photo_cannot_be_changed(api, demo_house):
    pet = demo_house["pet"]
    assert api("u_kenji", "PATCH", f"/api/pets/{pet}", json={"name": "Renamed", "condition_codes": []}).status_code == 403
    assert api("u_kenji", "DELETE", f"/api/pets/{pet}/photo").status_code == 403
    assert api("u_bea", "POST", f"/api/pets/{pet}/photo", files={"file": ("x.jpg", b"not an image", "image/jpeg")}).status_code == 403
    p = api("u_kenji", "GET", f"/api/pets/{pet}").json()["pet"]
    assert p["name"] == "Juniper" and p["conditions"][0]["code"] == "FCKD"


def test_recording_and_inviting_still_work_and_invited_visitors_stay_manageable(api, demo_house):
    pet = demo_house["pet"]
    r = api("u_bea", "POST", f"/api/pets/{pet}/observations/text", json={"text": "Juniper drank more water today"})
    assert r.status_code == 200, r.text
    assert api("u_omar", "POST", f"/api/pets/{pet}/observations/text", json={"text": "ate"}).status_code == 403   # viewer
    code = api("u_kenji", "POST", f"/api/pets/{pet}/invites", json={"role": "viewer"}).json()["code"]
    assert api("u_lee", "POST", "/api/invites/accept", json={"code": code}).status_code == 200
    lee = next(c for c in api("u_kenji", "GET", f"/api/pets/{pet}/caregivers").json() if c["user_id"] == "u_lee")
    assert lee["protected"] is False
    assert api("u_kenji", "PATCH", f"/api/pets/{pet}/caregivers/u_lee", json={"role": "editor"}).status_code == 200
    assert api("u_lee", "DELETE", f"/api/pets/{pet}/caregivers/u_lee").status_code == 200         # leaves


def test_a_real_accounts_pet_is_unaffected(api, demo_house):
    real = demo_house["real"]
    assert api("u_rita", "PATCH", f"/api/pets/{real}", json={"name": "Renamed cat"}).json()["name"] == "Renamed cat"
    assert api("u_rita", "DELETE", f"/api/pets/{real}/photo").status_code == 204
    code = api("u_rita", "POST", f"/api/pets/{real}/invites", json={"role": "editor"}).json()["code"]
    assert api("u_dan", "POST", "/api/invites/accept", json={"code": code}).status_code == 200
    assert api("u_rita", "PATCH", f"/api/pets/{real}/caregivers/u_dan", json={"role": "viewer"}).status_code == 200
    assert api("u_rita", "DELETE", f"/api/pets/{real}/caregivers/u_dan").status_code == 200
