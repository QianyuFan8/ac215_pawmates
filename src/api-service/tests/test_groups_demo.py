"""Group message access and shared-demo protection, database stubbed:  cd src/api-service && uv run pytest
The same rules against a real Postgres: tests/integration/test_demo_protection_db.py."""
import json

import pytest
from fastapi.testclient import TestClient

from app import access, config, demo
from app.main import app
from app.routers import misc

RITA = {"user_id": "u_rita", "display_name": "Rita", "zip_code": "02115", "interests": [], "is_demo": True}


class GroupDB:
    """groups: g_ckd (message 7 visible); Rita is not a member."""

    def __init__(self):
        self.reported = []

    def __call__(self, sql, params=(), one=False):
        s = " ".join(sql.split())
        if s.startswith("SELECT 1 FROM groups"):
            return {"x": 1} if params[0] == "g_ckd" else None
        if s.startswith("SELECT * FROM group_messages"):
            return [{"id": 7, "group_id": "g_ckd", "author": "Alex", "body": "Warm the fluids", "reported": False}]
        if s.startswith("UPDATE group_messages SET reported=true"):
            if params[0] == 7 and 7 not in self.reported:
                self.reported.append(7)
                return {"id": 7}
            return None
        if "FROM group_members" in s:
            return None
        return None if one else []


@pytest.fixture
def groups_db(monkeypatch):
    db = GroupDB()
    monkeypatch.setattr(misc, "q", db)
    return db


@pytest.fixture
def anonymous(monkeypatch, groups_db):
    """AUTH_MODE=google (production) and no session cookie."""
    monkeypatch.setattr(config, "AUTH_MODE", "google")
    monkeypatch.setattr(config, "SESSION_SECRET", "s" * 48)
    return TestClient(app)


@pytest.fixture
def signed_in(monkeypatch, groups_db):
    app.dependency_overrides[access.current_user] = lambda: RITA
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------- groups ----------------
@pytest.mark.parametrize("method, path", [
    ("GET", "/api/groups/g_ckd/messages"), ("POST", "/api/groups/messages/7/report"),
    ("POST", "/api/groups/g_ckd/messages"), ("GET", "/api/groups"), ("POST", "/api/groups/g_ckd/join")])
def test_anonymous_group_requests_are_refused(anonymous, groups_db, method, path):
    r = anonymous.request(method, path, json={"body": "hi"} if method == "POST" else None)
    assert r.status_code == 401
    assert groups_db.reported == []                      # nothing was hidden


def test_a_signed_in_caregiver_can_preview_a_group_before_joining(signed_in):
    r = signed_in.get("/api/groups/g_ckd/messages")
    assert r.status_code == 200 and r.json()[0]["body"] == "Warm the fluids"
    assert signed_in.get("/api/groups/g_nope/messages").status_code == 404
    assert signed_in.get("/api/groups/g_ckd/messages?limit=1000").status_code == 422     # pages are bounded


def test_posting_still_needs_membership(signed_in):
    assert signed_in.post("/api/groups/g_ckd/messages", json={"body": "hello"}).status_code == 403


def test_a_member_cannot_post_an_empty_message(signed_in, groups_db, monkeypatch):
    posted = []

    def member_db(sql, params=(), one=False):
        s = " ".join(sql.split())
        if s.startswith("SELECT 1 FROM group_members"):
            return {"x": 1}
        if s.startswith("INSERT INTO group_messages"):
            posted.append(params[3])
            return {"id": 8, "author_id": params[2], "body": params[3]}
        return groups_db(sql, params, one)
    monkeypatch.setattr(misc, "q", member_db)
    for blank in ["", "   ", "\n\t "]:
        r = signed_in.post("/api/groups/g_ckd/messages", json={"body": blank})
        assert r.status_code == 422 and r.json()["detail"] == "Write a message before sending."
    assert posted == []                                   # nothing was stored
    r = signed_in.post("/api/groups/g_ckd/messages", json={"body": "  Warm the fluids first  "})
    assert r.status_code == 200 and r.json()["author_id"] == "u_rita"


def test_reporting_hides_a_message_once_and_unknown_ids_are_404(signed_in, groups_db):
    assert signed_in.post("/api/groups/messages/7/report").status_code == 200
    assert groups_db.reported == [7]
    assert signed_in.post("/api/groups/messages/7/report").status_code == 404           # already hidden
    assert signed_in.post("/api/groups/messages/999/report").status_code == 404


# ---------------- which demo households are protected ----------------
@pytest.fixture
def cases(tmp_path, monkeypatch):
    """Two seeded households: a single-owner case and a shared one, as data/observations lays them out."""
    obs = tmp_path / "observations"
    for case, prof in {
        "case01": {"user": {"user_id": "u_rita"}, "pet": {"pet_id": "p_mimi"}},
        "case11": {"user": {"user_id": "u_rita"}, "pet": {"pet_id": "p_pepper"},
                   "caregivers": [{"user_id": "u_rita", "role": "owner"}, {"user_id": "u_dan", "role": "editor"}]},
        "broken": None,
    }.items():
        (obs / case).mkdir(parents=True)
        (obs / case / "pet_profile.json").write_text("{not json" if prof is None else json.dumps(prof))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(demo, "ENABLED", True)
    demo.seeded.cache_clear()
    yield
    demo.seeded.cache_clear()


def test_seeded_households_come_from_the_case_profiles(cases):
    assert demo.seeded() == {"p_mimi": {"u_rita": "owner"}, "p_pepper": {"u_rita": "owner", "u_dan": "editor"}}


@pytest.mark.parametrize("owner_is_demo, pet, user, protected", [
    (True, "p_pepper", "u_dan", True),          # seeded member of a seeded pet with a demo owner
    (True, "p_pepper", "u_lee", False),         # someone a visitor invited later
    (True, "p_new123", "u_rita", False),        # a pet a visitor added
    (False, "p_pepper", "u_dan", False),        # same id, but owned by a real account
])
def test_only_seeded_members_of_demo_owned_seeded_pets_are_protected(cases, monkeypatch, owner_is_demo, pet, user,
                                                                     protected):
    monkeypatch.setattr(demo, "q", lambda sql, params=(), one=False: {"is_demo": owner_is_demo})
    assert demo.protected_member(pet, user) is protected


def test_protection_can_be_switched_off(cases, monkeypatch):
    monkeypatch.setattr(demo, "q", lambda sql, params=(), one=False: {"is_demo": True})
    assert demo.protected_pet("p_mimi") is True
    monkeypatch.setattr(demo, "ENABLED", False)
    assert demo.protected_pet("p_mimi") is False
