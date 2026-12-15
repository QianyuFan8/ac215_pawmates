"""Who is calling, and what may they do with this pet.

Identity (AUTH_MODE):
  demo    (default) the caller picks who they are: header X-User-Id, else cookie bp_user, else DEMO_USER_ID.
          The demo user switcher sets the cookie, so <audio src> and PDF links carry it too. Anyone can be
          anyone: for local runs and tests only.
  google  a signed session cookie from Google, password or demo sign-in. X-User-Id and bp_user are ignored.
          No valid session = 401.

Access: a pet's caregivers are rows in pet_caregivers with role owner > editor > viewer. A membership counts
while status='active' and valid_until has not passed (temporary caregivers). A caller who is not a caregiver
of the pet gets 404, not 403, so pet ids cannot be probed.
"""
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from . import config, demo, signin
from .db import q

RANK = {"viewer": 1, "editor": 2, "owner": 3}

def active(alias: str = "") -> str:
    """SQL condition: a pet_caregivers row that grants access right now."""
    a = f"{alias}." if alias else ""
    return f"{a}status = 'active' AND ({a}valid_until IS NULL OR {a}valid_until > now())"


def current_user(request: Request) -> dict:
    claims = None
    if config.AUTH_MODE == "demo":
        uid = (request.headers.get("x-user-id") or request.cookies.get("bp_user") or config.DEMO_USER_ID).strip()
    else:
        claims = signin.session_claims(request.cookies.get(signin.COOKIE))
        if not claims:
            raise HTTPException(401, "sign in first")
        uid = claims["u"]
    u = q("SELECT user_id, display_name, zip_code, interests, is_demo FROM users WHERE user_id=%s AND NOT is_persona",
          (uid,), one=True)
    if not u:
        raise HTTPException(401, f"unknown user {uid!r}" if config.AUTH_MODE == "demo" else "sign in first")
    if claims and u["is_demo"] and not (uid in demo.USER_IDS and config.DEMO_LOGIN and claims.get("password") is True):
        raise HTTPException(401, "Sign in with the demo username and password.")
    return u


def membership(pet_id: str, user_id: str) -> dict | None:
    return q(f"""SELECT role, relation, valid_until FROM pet_caregivers
                 WHERE pet_id=%s AND user_id=%s AND {active()}""", (pet_id, user_id), one=True)


@dataclass
class PetAccess:
    pet_id: str
    user: dict
    role: str
    relation: str | None = None

    @property
    def user_id(self) -> str:
        return self.user["user_id"]

    def at_least(self, role: str) -> bool:
        return RANK[self.role] >= RANK[role]


def check(pet_id: str, user: dict, min_role: str = "viewer") -> PetAccess:
    if demo.is_shared(user) and pet_id not in demo.case_ids(user["user_id"]):
        raise HTTPException(404, "pet not found")
    m = membership(pet_id, user["user_id"])
    if not m:
        raise HTTPException(404, "pet not found")
    acc = PetAccess(pet_id, user, m["role"], m.get("relation"))
    if not acc.at_least(min_role):
        raise HTTPException(403, f"needs {min_role} access to this pet (you are {acc.role})")
    return acc


def pet_role(min_role: str):
    """Route dependency: `acc: PetAccess = Depends(pet_role("editor"))` on a route with a {pet_id} path param."""
    def dep(pet_id: str, user: dict = Depends(current_user)) -> PetAccess:
        return check(pet_id, user, min_role)
    dep.__name__ = f"pet_role_{min_role}"
    return dep


def can_resolve(acc: PetAccess, pending: dict, author_id: str | None) -> bool:
    """Who may answer a pending action: the owner always; otherwise an editor who is one of its assignees,
    or - when nobody was assigned - the caregiver whose note raised it."""
    if acc.role == "owner":
        return True
    if not acc.at_least("editor"):
        return False
    assignees = pending.get("assignees") or []
    return acc.user_id in assignees if assignees else acc.user_id == author_id
