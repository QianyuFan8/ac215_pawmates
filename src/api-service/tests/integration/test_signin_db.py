"""Real sign-in (AUTH_MODE=google) against a REAL Postgres; Google's token check is stubbed (the token is "<sub>|<email>|<padding>").
Skipped unless TEST_DATABASE_URL is set; the database is WIPED (see conftest.py):

    TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/bp_test uv run pytest tests/integration -v
"""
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


def test_demo_sign_in_reaches_the_seeded_households_but_never_a_real_account(site):
    b = site.browser()
    assert b.post("/api/auth/demo", json={"user_id": "u_rita"}).status_code == 200
    assert [p["name"] for p in b.get("/api/me").json()["pets"]] == ["Mimi"]
    real = site.q("SELECT user_id FROM user_identities WHERE subject='g-alex'", one=True)["user_id"]
    assert site.browser().post("/api/auth/demo", json={"user_id": real}).status_code == 404
    assert site.browser().post("/api/auth/demo", json={"user_id": "u_sam"}).status_code == 404     # not a demo user
    listed = {u["user_id"] for u in site.browser().get("/api/demo/users").json()}
    assert listed == {"u_rita", "u_dan"}


def test_a_real_account_joins_a_pet_with_the_owners_code(site):
    rita = site.browser()
    rita.post("/api/auth/demo", json={"user_id": "u_rita"})
    code = rita.post(f"/api/pets/{site.mimi}/invites", json={"role": "editor", "relation": "partner"}).json()["code"]
    alex = site.browser()
    site.google(alex, "g-alex", "alex@example.com")
    assert alex.get(f"/api/pets/{site.mimi}").status_code == 404                                  # not yet
    assert alex.post("/api/invites/accept", json={"code": code}).status_code == 200
    assert [(p["name"], p["role"]) for p in alex.get("/api/me").json()["pets"]] == [("Mimi", "editor")]
    names = {c["display_name"] for c in rita.get(f"/api/pets/{site.mimi}").json()["caregivers"]}
    assert names == {"Rita", "Alex"}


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
