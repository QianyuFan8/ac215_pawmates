import sys
from pathlib import Path

import pytest

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))                       # import app.* like the container does
sys.path.insert(0, str(SERVICE.parents[1] / "tools"))  # tools/evaluate_case.py

RITA = {"user_id": "u_rita", "display_name": "Rita", "zip_code": "02115", "interests": []}


class Caregivers:
    """Who is calling and who cares for which pet, for route tests without a database."""

    def __init__(self, monkeypatch):
        from app import access
        self.access = access
        self.roles = {("p_mimi", "u_rita"): "owner"}          # (pet_id, user_id) -> role
        monkeypatch.setattr(access, "membership", lambda pet_id, user_id: (
            {"role": self.roles[(pet_id, user_id)], "relation": None, "valid_until": None}
            if (pet_id, user_id) in self.roles else None))
        self.apps = []

    def as_user(self, app, user: dict = RITA):
        app.dependency_overrides[self.access.current_user] = lambda: user
        self.apps.append(app)


@pytest.fixture
def caregivers(monkeypatch):
    """Default: Rita owns p_mimi. `caregivers.roles[(pet, user)] = role` adds one, `as_user(app, user)` sets the caller."""
    c = Caregivers(monkeypatch)
    yield c
    for app in c.apps:
        app.dependency_overrides.clear()
