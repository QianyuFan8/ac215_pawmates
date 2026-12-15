"""Real sign-in (app/signin.py, routers/signin.py), database and Google stubbed:  cd src/api-service && uv run pytest
The same flow against a real Postgres (first sign-in creates the user, demo sign-in, invites): tests/integration/test_signin_db.py."""
import pytest
from fastapi.testclient import TestClient

from app import access, config, signin
from app.main import app
from app.routers import signin as routes

SECRET = "s" * 48
RITA = {"user_id": "u_rita", "display_name": "Rita", "zip_code": "02115", "interests": [], "is_demo": True}


@pytest.fixture
def google(monkeypatch):
    """AUTH_MODE=google with a session key; the users table is {u_rita (demo), u_real (signed up)}."""
    monkeypatch.setattr(config, "AUTH_MODE", "google")
    monkeypatch.setattr(config, "SESSION_SECRET", SECRET)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "client-123.apps.googleusercontent.com")
    monkeypatch.setattr(config, "SESSION_COOKIE_SECURE", False)        # TestClient talks plain http
    monkeypatch.setattr(config, "DEMO_LOGIN", True)
    users = {"u_rita": RITA, "u_real": {**RITA, "user_id": "u_real", "display_name": "Alex", "is_demo": False}}
    monkeypatch.setattr(access, "q", lambda sql, params=(), one=False: users.get(params[0]))
    return TestClient(app)


def me(client, **kw):
    return client.get("/api/pets/p_none", **kw)       # any route behind current_user; 404 = signed in, no such pet


# ---------------- the session cookie ----------------
def test_a_session_names_its_user_until_it_expires(monkeypatch):
    monkeypatch.setattr(config, "SESSION_SECRET", SECRET)
    t = signin.sign("u_rita", now=1000)
    assert signin.session_user(t, now=1001) == "u_rita"
    assert signin.session_user(t, now=1000 + config.SESSION_DAYS * 86400 + 1) is None


@pytest.mark.parametrize("bad", ["", "garbage", "a.b.c", "!!!.???", "eyJ1IjoidV9yaXRhIn0.AAAA"])
def test_malformed_cookies_are_no_session(monkeypatch, bad):
    monkeypatch.setattr(config, "SESSION_SECRET", SECRET)
    assert signin.session_user(bad) is None


def test_a_forged_or_edited_session_is_rejected(monkeypatch):
    monkeypatch.setattr(config, "SESSION_SECRET", SECRET)
    body, mac = signin.sign("u_dan").split(".")
    other_body = signin.sign("u_rita").split(".")[0]
    assert signin.session_user(f"{other_body}.{mac}") is None              # someone else's payload, Dan's MAC
    monkeypatch.setattr(config, "SESSION_SECRET", "t" * 48)
    assert signin.session_user(f"{body}.{mac}") is None                    # a new key signs everyone out


def test_sign_in_refuses_to_start_half_configured(monkeypatch):
    monkeypatch.setattr(config, "AUTH_MODE", "google")
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(config, "SESSION_SECRET", SECRET)
    with pytest.raises(RuntimeError, match="GOOGLE_CLIENT_ID"):
        signin.check_config()
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "x")
    monkeypatch.setattr(config, "SESSION_SECRET", "short")
    with pytest.raises(RuntimeError, match="32 characters"):
        signin.check_config()
    monkeypatch.setattr(config, "AUTH_MODE", "goggle")
    with pytest.raises(RuntimeError, match="demo or google"):
        signin.check_config()


# ---------------- who is calling under AUTH_MODE=google ----------------
def test_without_a_session_every_route_is_401_and_the_demo_header_is_ignored(google):
    assert me(google).status_code == 401
    assert me(google, headers={"X-User-Id": "u_rita"}).status_code == 401
    google.cookies.set("bp_user", "u_rita")
    assert me(google).status_code == 401


def test_a_valid_session_is_the_caller(google):
    google.cookies.set(signin.COOKIE, signin.sign("u_real"))
    assert me(google).status_code == 404                                # signed in; the pet does not exist
    google.cookies.set(signin.COOKIE, signin.sign("u_gone"))
    assert me(google).status_code == 401                                 # the user was deleted


# ---------------- sign-in routes ----------------
def test_the_sign_in_page_learns_what_is_offered(google, monkeypatch):
    assert google.get("/api/auth/config").json() == {
        "mode": "google", "google_client_id": "client-123.apps.googleusercontent.com", "demo_login": True}
    monkeypatch.setattr(config, "AUTH_MODE", "demo")
    assert google.get("/api/auth/config").json() == {"mode": "demo", "google_client_id": None, "demo_login": False}


def test_google_sign_in_sets_an_httponly_session_cookie(google, monkeypatch):
    monkeypatch.setattr(config, "SESSION_COOKIE_SECURE", True)
    monkeypatch.setattr(signin, "verify_google", lambda cred: {"sub": "g-1", "email": "alex@example.com"})
    monkeypatch.setattr(signin, "user_for_google", lambda info: "u_real")
    r = google.post("/api/auth/google", json={"credential": "x" * 40})
    assert r.status_code == 200 and r.json() == {"user_id": "u_real"}
    c = r.headers["set-cookie"]
    assert c.startswith(f"{signin.COOKIE}=") and "HttpOnly" in c and "Secure" in c and "SameSite=lax" in c
    assert signin.session_user(c.split(";")[0].split("=", 1)[1]) == "u_real"


def test_a_bad_google_token_is_401(google, monkeypatch):
    from google.oauth2 import id_token

    def reject(*a, **k):
        raise ValueError("Token expired")
    monkeypatch.setattr(id_token, "verify_oauth2_token", reject)
    r = google.post("/api/auth/google", json={"credential": "x" * 40})
    assert r.status_code == 401 and "Token expired" in r.json()["detail"] and signin.COOKIE not in r.cookies


def test_an_unverified_google_email_is_refused(google, monkeypatch):
    from google.oauth2 import id_token
    monkeypatch.setattr(id_token, "verify_oauth2_token", lambda *a, **k: {"sub": "g-2", "email_verified": False})
    assert google.post("/api/auth/google", json={"credential": "x" * 40}).status_code == 401


def test_the_token_must_be_for_our_client_id(google, monkeypatch):
    from google.oauth2 import id_token
    seen = {}
    monkeypatch.setattr(id_token, "verify_oauth2_token",
                        lambda tok, req, audience: seen.setdefault("aud", audience) and {"sub": "g", "email_verified": True})
    monkeypatch.setattr(signin, "user_for_google", lambda info: "u_real")
    google.post("/api/auth/google", json={"credential": "x" * 40})
    assert seen["aud"] == "client-123.apps.googleusercontent.com"


def test_passwordless_demo_sign_in_and_legacy_sessions_are_rejected(google):
    assert google.post("/api/auth/demo", json={"user_id": "u_rita"}).status_code == 404
    google.cookies.set(signin.COOKIE, signin.sign("u_rita"))
    assert me(google).status_code == 401


def test_sign_out_deletes_the_session(google):
    google.cookies.set(signin.COOKIE, signin.sign("u_real"))
    r = google.post("/api/auth/logout")
    assert r.status_code == 200 and f'{signin.COOKIE}=""' in r.headers["set-cookie"] and "Max-Age=0" in r.headers["set-cookie"]


def test_sign_in_routes_are_off_in_demo_mode(monkeypatch):
    monkeypatch.setattr(config, "AUTH_MODE", "demo")
    c = TestClient(app)
    assert c.post("/api/auth/google", json={"credential": "x" * 40}).status_code == 404
    assert c.post("/api/auth/demo", json={"user_id": "u_rita"}).status_code == 404
    assert c.post("/api/auth/password", json={"email": "alex@example.test", "password": "password"}).status_code == 404


def test_password_errors_do_not_echo_credentials(google):
    r = google.post("/api/auth/register", json={"email": "alex@example.test", "password": "secret"})
    assert r.status_code == 422
    assert "secret" not in r.text
    assert google.post("/api/auth/register", json=["a secret password"]).status_code == 422
    assert google.post("/api/auth/password", json={"email": "alex", "password": "some password"}).status_code == 422


def test_password_changes_require_same_origin_and_an_authenticated_user(google):
    body = {"email": "alex@example.test", "password": "correct horse battery staple"}
    assert google.post("/api/auth/register", json=body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert google.put("/api/auth/password", json=body, headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert google.put("/api/auth/password", json=body).status_code == 401


def test_sign_in_routes_are_documented():
    paths = {r.path for r in app.routes}
    assert {"/api/auth/config", "/api/auth/google", "/api/auth/password", "/api/auth/logout"} <= paths
    assert routes.router.prefix == "/api/auth"
