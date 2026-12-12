"""Who may do what with which pet (app/access.py), database stubbed:  cd src/api-service && uv run pytest
Rita owns p_mimi; Dan is an editor, Sam a viewer, Lee not a caregiver. The same rules against a real
Postgres: tests/integration/test_caregivers_db.py."""
import pytest
from fastapi.testclient import TestClient

from app.access import PetAccess, can_resolve
from app.main import app
from app.routers import observations, pets

DAN = {"user_id": "u_dan", "display_name": "Dan", "zip_code": None, "interests": []}
SAM = {"user_id": "u_sam", "display_name": "Sam", "zip_code": None, "interests": []}
LEE = {"user_id": "u_lee", "display_name": "Lee", "zip_code": None, "interests": []}
RITA = {"user_id": "u_rita", "display_name": "Rita", "zip_code": "02115", "interests": []}


@pytest.fixture
def household(caregivers):
    caregivers.roles.update({("p_mimi", "u_dan"): "editor", ("p_mimi", "u_sam"): "viewer"})
    client = TestClient(app)

    def call(user, method, path, **kw):
        caregivers.as_user(app, user)
        return client.request(method, path, **kw)
    return call


@pytest.fixture
def agent(monkeypatch):
    """The text-note route with the database and the agent stubbed out."""
    monkeypatch.setattr(observations, "save_message", lambda *a, **k: None)
    monkeypatch.setattr(observations, "q", lambda sql, params=(), one=False: {"x": 1} if one else [])
    monkeypatch.setattr(observations.pipeline, "process_message",
                        lambda store, msg: {"message_id": msg["message_id"], "status": "done", "items": []})


# ---------------- role matrix ----------------
@pytest.mark.parametrize("user,status", [(RITA, 200), (DAN, 200), (SAM, 403), (LEE, 404)])
def test_recording_a_note_needs_editor(household, agent, user, status):
    assert household(user, "POST", "/api/pets/p_mimi/observations/text", json={"text": "ate well"}).status_code == status


@pytest.mark.parametrize("user,status", [(RITA, 200), (DAN, 200), (SAM, 200), (LEE, 404)])
def test_every_caregiver_can_read_the_timeline_but_strangers_cannot_see_the_pet(household, monkeypatch, user, status):
    monkeypatch.setattr(observations, "q", lambda sql, params=(), one=False: [])
    assert household(user, "GET", "/api/pets/p_mimi/timeline").status_code == status


@pytest.mark.parametrize("user,status", [(RITA, 201), (DAN, 403), (SAM, 403), (LEE, 404)])
def test_only_the_owner_invites(household, monkeypatch, user, status):
    monkeypatch.setattr(pets, "q", lambda sql, params=(), one=False: None)
    r = household(user, "POST", "/api/pets/p_mimi/invites", json={"role": "viewer", "relation": "pet sitter"})
    assert r.status_code == status
    if status == 201:
        assert len(r.json()["code"]) == 9 and r.json()["code"][4] == "-"


def test_an_invite_cannot_make_a_second_owner(household):
    assert household(RITA, "POST", "/api/pets/p_mimi/invites", json={"role": "owner"}).status_code == 422


@pytest.mark.parametrize("user,status", [(RITA, 200), (DAN, 200), (SAM, 403)])
def test_a_report_needs_editor(household, monkeypatch, user, status):
    monkeypatch.setattr(pets.report, "build", lambda pet, start, end: {"report_id": "rp_1"})
    r = household(user, "POST", "/api/pets/p_mimi/reports", json={"start": "2026-09-21", "end": "2026-10-01"})
    assert r.status_code == status


def test_editors_cannot_remove_others_but_can_leave(household, monkeypatch):
    monkeypatch.setattr(pets, "q", lambda sql, params=(), one=False: {"role": "viewer"} if one else None)
    assert household(DAN, "DELETE", "/api/pets/p_mimi/caregivers/u_sam").status_code == 403
    assert household(SAM, "DELETE", "/api/pets/p_mimi/caregivers/u_sam").status_code == 200       # leaving
    assert household(RITA, "DELETE", "/api/pets/p_mimi/caregivers/u_sam").status_code == 200


def test_the_owner_cannot_be_removed(household, monkeypatch):
    monkeypatch.setattr(pets, "q", lambda sql, params=(), one=False: {"role": "owner"} if one else None)
    assert household(RITA, "DELETE", "/api/pets/p_mimi/caregivers/u_rita").status_code == 400


# ---------------- pending actions ----------------
def _pending(monkeypatch, *, author="u_rita", assignees=(), stale=False, pet="p_mimi"):
    p = {"pending_id": 7, "state": "open", "pet_id": pet, "message_id": "m1", "kind": "confirm",
         "assignees": list(assignees), "target_event_id": None, "target_version": None}
    monkeypatch.setattr(observations.store, "get_pending", lambda pid: p)
    applied = []

    def resolve(store, pid, choice, msg):
        if stale and choice not in observations.pipeline.LEAVES_EVENT_AS_IS:
            raise observations.pipeline.StaleProposal(2, 1)
        applied.append((choice, msg["user_id"]))
        return {"decision": choice}
    monkeypatch.setattr(observations.pipeline, "resolve_pending", resolve)

    def fake_q(sql, params=(), one=False):
        if "FROM messages" in sql:
            return {"message_id": "m1", "pet_id": pet, "user_id": author}
        return None
    monkeypatch.setattr(observations, "q", fake_q)
    return applied


def test_a_proposal_waits_for_the_caregiver_who_wrote_the_note(household, monkeypatch):
    applied = _pending(monkeypatch, author="u_rita")
    r = household(DAN, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "confirm"})
    assert r.status_code == 403 and "another caregiver" in r.json()["detail"]
    assert household(RITA, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "confirm"}).status_code == 200
    assert applied == [("confirm", "u_rita")]


def test_an_assignee_may_resolve_and_the_owner_always_may(household, monkeypatch):
    _pending(monkeypatch, author="u_dan", assignees=["u_dan"])
    assert household(DAN, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "use_new"}).status_code == 200
    assert household(RITA, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "use_new"}).status_code == 200
    assert household(SAM, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "use_new"}).status_code == 403


def test_a_pending_item_of_another_pet_is_404(household, monkeypatch):
    _pending(monkeypatch, pet="p_oliver")
    assert household(RITA, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "confirm"}).status_code == 404


def test_a_stale_proposal_is_refused_but_can_still_be_discarded(household, monkeypatch):
    """Dan's supplement was proposed against v1; Rita has since corrected the event to v2 (the router's 409)."""
    applied = _pending(monkeypatch, author="u_dan", stale=True)
    r = household(DAN, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "confirm"})
    assert r.status_code == 409 and "v2" in r.json()["detail"] and applied == []     # the check itself: test_agent_caregivers
    assert household(DAN, "POST", "/api/pets/p_mimi/pending/7", json={"choice": "discard"}).status_code == 200


def test_reply_to_must_be_a_note_about_the_same_pet(household, monkeypatch):
    monkeypatch.setattr(observations, "q", lambda sql, params=(), one=False: None)
    r = household(RITA, "POST", "/api/pets/p_mimi/observations/text", json={"text": "yesterday", "reply_to": "m_other"})
    assert r.status_code == 404


# ---------------- can_resolve ----------------
@pytest.mark.parametrize("role,user,assignees,author,ok", [
    ("owner", "u_rita", [], "u_dan", True),
    ("editor", "u_dan", [], "u_dan", True),
    ("editor", "u_dan", [], "u_rita", False),
    ("editor", "u_dan", ["u_dan", "u_rita"], "u_rita", True),
    ("editor", "u_kim", ["u_dan"], "u_kim", False),       # assigned to someone else, even though Kim wrote the note
    ("viewer", "u_sam", ["u_sam"], "u_sam", False),       # viewers never write to the record
])
def test_can_resolve(role, user, assignees, author, ok):
    acc = PetAccess("p_mimi", {"user_id": user}, role)
    assert can_resolve(acc, {"assignees": assignees}, author) is ok


# ---------------- editing the pet's details ----------------
@pytest.mark.parametrize("user,status", [(RITA, 200), (DAN, 403), (SAM, 403), (LEE, 404)])
def test_only_the_owner_edits_the_pets_details(household, monkeypatch, user, status):
    monkeypatch.setattr(pets, "q", lambda sql, params=(), one=False: {"pet_id": "p_mimi"} if one else [])
    r = household(user, "PATCH", "/api/pets/p_mimi", json={"care_plan": ["Renal diet"]})
    assert r.status_code == status
