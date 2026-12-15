"""Real sign-in (AUTH_MODE=google) against a REAL Postgres; Google's token check is stubbed (the token is "<sub>|<email>|<padding>").
Skipped unless TEST_DATABASE_URL is set; the database is WIPED (see conftest.py):

    TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/bp_test uv run pytest tests/integration -v
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DB = os.getenv("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DB, reason="set TEST_DATABASE_URL to a scratch database to run")
MIGRATION = Path(__file__).resolve().parents[4] / "db" / "init" / "004_signin.sql"


@pytest.fixture(scope="module")
def site(api):
    """Rita owns Mimi (demo-mode setup through `api`), then the deployment switches to Google sign-in."""
    from app import config, signin
    from app.db import q
    from app.main import app
    mimi = api("u_rita", "POST", "/api/pets", json={"name": "Mimi", "condition_codes": ["FCKD"]}).json()["pet_id"]
    q("UPDATE users SET is_demo = TRUE WHERE user_id IN ('u_rita', 'u_dan')")      # what the seed does
    saved = {k: getattr(config, k) for k in ("AUTH_MODE", "SESSION_SECRET", "GOOGLE_CLIENT_ID", "SESSION_COOKIE_SECURE",
                                             "DEMO_LOGIN")}
    config.AUTH_MODE, config.SESSION_SECRET, config.GOOGLE_CLIENT_ID = "google", "k" * 48, "client-123"
    config.SESSION_COOKIE_SECURE, config.DEMO_LOGIN = False, True
    real_verify = signin.verify_google

    def fake_verify(cred):
        sub, email, _ = cred.split("|")
        return {"sub": sub, "email": email, "email_verified": True, "given_name": email.split("@")[0].title()}
    signin.verify_google = fake_verify

    class Site:
        pass
    s = Site()
    s.mimi, s.q = mimi, q
    s.browser = lambda: TestClient(app)            # a fresh cookie jar = a different browser

    def google(client, sub, email):
        r = client.post("/api/auth/google", json={"credential": f"{sub}|{email}|" + "x" * 20})
        assert r.status_code == 200, r.text
        return r.json()["user_id"]
    s.google = google
    yield s
    signin.verify_google = real_verify
    for k, v in saved.items():
        setattr(config, k, v)


def test_the_first_google_sign_in_creates_an_account_with_no_pets(site):
    b = site.browser()
    uid = site.google(b, "g-alex", "alex@example.com")
    me = b.get("/api/me").json()
    assert me["user"]["user_id"] == uid and me["user"]["display_name"] == "Alex" and me["pets"] == []
    assert me["user"]["is_demo"] is False and me["auth_mode"] == "google" and me["demo_login"] is True
    # signing in again - another browser, a changed email - is the same account
    again = site.google(site.browser(), "g-alex", "alex@new.example.com")
    assert again == uid
    assert site.q("SELECT email FROM user_identities WHERE subject='g-alex'", one=True)["email"] == "alex@new.example.com"
    assert site.q("SELECT count(*) AS n FROM users WHERE display_name='Alex' AND NOT is_persona", one=True)["n"] == 1


def test_the_demo_header_and_cookie_no_longer_choose_who_you_are(site):
    b = site.browser()
    assert b.get("/api/me", headers={"X-User-Id": "u_rita"}).status_code == 401
    b.cookies.set("bp_user", "u_rita")
    assert b.get(f"/api/pets/{site.mimi}").status_code == 401


def test_google_user_can_optionally_add_password_to_existing_account(site):
    b = site.browser()
    uid = site.google(b, "g-link", "link@example.com")
    assert b.get("/api/auth/password").json() == {"email": None, "can_add": True}
    pet = b.post("/api/pets", json={"name": "Coal"}).json()["pet_id"]
    credentials = {"email": "Linked.User@example.test", "password": "violet leaves at midnight"}
    assert b.put("/api/auth/password", json=credentials).status_code == 201
    assert b.get("/api/auth/password").json()["email"] == "linked.user@example.test"
    assert b.put("/api/auth/password", json={**credentials, "email": "other@example.test"}).status_code == 409
    assert site.google(site.browser(), "g-link", "changed@example.com") == uid

    second = site.browser()
    assert second.post("/api/auth/password", json=credentials).json() == {"user_id": uid}
    assert second.get("/api/me").json()["pets"][0]["pet_id"] == pet


def test_password_registration_and_retries(site, monkeypatch):
    from app import passwords

    monkeypatch.setattr(passwords, "_max_failures", 2)
    b = site.browser()
    credentials = {"email": "New_User@betterpaws.com", "password": "waves over the shore"}
    created = b.post("/api/auth/register", json=credentials)
    assert created.status_code == 201
    assert b.get("/api/me").json()["user"]["user_id"] == created.json()["user_id"]
    assert b.get("/api/me").json()["pets"] == []
    assert b.post("/api/auth/register", json={**credentials, "email": "new_user@betterpaws.com"}).status_code == 409
    assert site.q("SELECT count(*) AS n FROM users WHERE display_name='new_user'", one=True)["n"] == 1

    b.post("/api/auth/logout")
    wrong = {**credentials, "password": "wrong password"}
    assert b.post("/api/auth/password", json=wrong).status_code == 401
    assert b.post("/api/auth/password", json=wrong).status_code == 401
    assert b.post("/api/auth/password", json=credentials).status_code == 429
    site.q("UPDATE password_credentials SET attempt_until=now() WHERE email='new_user@betterpaws.com'")
    assert b.post("/api/auth/password", json=credentials).json() == created.json()


def test_email_migration_keeps_existing_credentials(site):
    from app import demo, passwords

    password = "same password after migration"
    salt, digest = passwords.hash_new(password)
    site.q("INSERT INTO users(user_id, display_name) VALUES ('u_legacy_test', 'Legacy')")
    site.q("""INSERT INTO password_credentials(username, user_id, salt, password_hash)
              VALUES ('prior_login', 'u_legacy_test', %s, %s), ('demo_rita', 'u_rita', %s, %s)""",
           (salt, digest, salt, digest))
    try:
        site.q((MIGRATION.parent / "008_password_email.sql").read_text())
        for email, user_id in (("prior_login@" + demo.LEGACY_DOMAIN, "u_legacy_test"),
                               ("demo_rita@" + demo.DEMO_DOMAIN, "u_rita")):
            response = site.browser().post("/api/auth/password", json={"email": email, "password": password})
            assert response.status_code == 200 and response.json()["user_id"] == user_id
    finally:
        site.q("DELETE FROM password_credentials WHERE username IN ('prior_login', 'demo_rita')")


def test_demo_passwords_preserve_the_three_seeded_roles(site, tmp_path, monkeypatch):
    from app import config, demo, passwords, signin

    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    case = tmp_path / "observations" / "case11"
    case.mkdir(parents=True)
    (case / "pet_profile.json").write_text(json.dumps({
        "pet": {"pet_id": site.mimi},
        "user": {"user_id": "u_rita"},
        "caregivers": [{"user_id": user_id} for user_id in demo.USER_IDS],
    }))
    site.q("INSERT INTO users(user_id, display_name, is_demo) VALUES ('u_mia', 'Mia', TRUE)")
    site.q("""INSERT INTO pet_caregivers(pet_id, user_id, role)
              VALUES (%s, 'u_dan', 'editor'), (%s, 'u_mia', 'viewer')""", (site.mimi, site.mimi))
    site.q("INSERT INTO pets(pet_id, owner_id, name) VALUES ('p_unlisted', 'u_rita', 'Unlisted')")
    site.q("INSERT INTO pet_caregivers(pet_id, user_id, role) VALUES ('p_unlisted', 'u_rita', 'owner')")
    password = "the demo password for this test"
    credentials = {email: passwords.hash_new(password) for email in demo.ACCOUNTS}
    assert demo.provision(credentials) == dict.fromkeys(demo.ACCOUNTS, [site.mimi])
    anonymous = site.browser()
    assert anonymous.get(f"/api/pets/{site.mimi}").status_code == 401
    assert anonymous.post("/api/auth/demo", json={"user_id": "u_rita"}).status_code == 404
    anonymous.cookies.set(signin.COOKIE, signin.sign("u_rita"))
    assert anonymous.get("/api/me").status_code == 401
    assert anonymous.post("/api/auth/password", json={"email": "demo_rita@betterpaws.com", "password": "bad password"}).status_code == 401

    for (email, user_id), role in zip(demo.ACCOUNTS.items(), ("owner", "editor", "viewer"), strict=True):
        b = site.browser()
        body = {"email": email, "password": password}
        r = b.post("/api/auth/password", json=body)
        assert r.status_code == 200 and r.json()["user_id"] == user_id
        assert [(p["pet_id"], p["role"]) for p in b.get("/api/me").json()["pets"]] == [(site.mimi, role)]
        assert b.get(f"/api/pets/{site.mimi}/reports").status_code == 200
        assert b.get("/api/pets/p_unlisted").status_code == 404
        assert b.patch(f"/api/pets/{site.mimi}", json={"name": "Mimi"}).status_code == (200 if role == "owner" else 403)
        # The editor-only route validates the observation after checking authorization.
        r = b.post(f"/api/pets/{site.mimi}/observations/text", json={})
        assert r.status_code == (403 if role == "viewer" else 422)
        assert b.delete(f"/api/pets/{site.mimi}/caregivers/u_mia").status_code == 403
        assert b.post("/api/pets", json={"name": "Private pet"}).status_code == 403
        assert b.post("/api/invites/accept", json={"code": "ABC123"}).status_code == 403
        assert b.put("/api/auth/password", json={"email": "renamed@example.test", "password": password}).status_code == 403
        assert anonymous.post("/api/auth/register", json=body).status_code == 409

    monkeypatch.setattr(config, "DEMO_LOGIN", False)
    assert b.get("/api/me").status_code == 401
    assert anonymous.post("/api/auth/password", json=body).status_code == 401


def test_a_real_account_joins_a_pet_with_the_owners_code(site):
    owner = site.browser()
    site.google(owner, "g-owner", "owner@example.com")
    pet = owner.post("/api/pets", json={"name": "Teddy"}).json()["pet_id"]
    code = owner.post(f"/api/pets/{pet}/invites", json={"role": "editor", "relation": "partner"}).json()["code"]
    alex = site.browser()
    site.google(alex, "g-friend", "friend@example.com")
    assert alex.get(f"/api/pets/{pet}").status_code == 404
    assert alex.post("/api/invites/accept", json={"code": code}).status_code == 200
    assert [(p["name"], p["role"]) for p in alex.get("/api/me").json()["pets"]] == [("Teddy", "editor")]
    names = {c["display_name"] for c in owner.get(f"/api/pets/{pet}").json()["caregivers"]}
    assert names == {"Owner", "Friend"}


def test_sign_out_ends_the_session(site):
    b = site.browser()
    site.google(b, "g-alex", "alex@example.com")
    assert b.get("/api/me").status_code == 200
    assert b.post("/api/auth/logout").status_code == 200
    assert b.get("/api/me").status_code == 401


def test_the_same_first_sign_in_twice_at_once_makes_one_account(site):
    with ThreadPoolExecutor(4) as pool:
        uids = list(pool.map(lambda _: site.google(site.browser(), "g-bo", "bo@example.com"), range(4)))
    assert len(set(uids)) == 1
    assert site.q("SELECT count(*) AS n FROM users WHERE email='bo@example.com'", one=True)["n"] == 1


def test_the_migration_reruns_without_turning_real_accounts_into_demo_ones(site):
    site.q(MIGRATION.read_text())
    assert site.q("SELECT bool_or(is_demo) AS d FROM users u JOIN user_identities i USING (user_id)", one=True)["d"] is False
    assert site.q("SELECT is_demo FROM users WHERE user_id='u_sam'", one=True)["is_demo"] is False
