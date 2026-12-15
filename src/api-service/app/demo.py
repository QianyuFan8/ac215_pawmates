"""Password sign-in for the original seeded demo caregivers."""
import json
from functools import lru_cache
from pathlib import Path

from . import config
from .db import tx

DEMO_DOMAIN = "betterpaws.com"
LEGACY_DOMAIN = "legacy.betterpaws.example"
ACCOUNTS = {
    f"demo_rita@{DEMO_DOMAIN}": "u_rita",
    f"demo_dan@{DEMO_DOMAIN}": "u_dan",
    f"demo_mia@{DEMO_DOMAIN}": "u_mia",
}
USER_IDS = tuple(ACCOUNTS.values())
LEGACY_USER_ID = "u_demo_viewer"


@lru_cache(maxsize=4)
def _case_assignments(data_dir: str) -> dict[str, set[str]]:
    assignments = {user_id: set() for user_id in USER_IDS}
    for path in Path(data_dir).glob("observations/*/pet_profile.json"):
        profile = json.loads(path.read_text())
        caregivers = profile.get("caregivers") or [profile["user"]]
        for caregiver in caregivers:
            user_id = caregiver["user_id"]
            if user_id in assignments:
                assignments[user_id].add(profile["pet"]["pet_id"])
    return assignments


def case_ids(user_id: str) -> set[str]:
    return _case_assignments(config.DATA_DIR).get(user_id, set())


def is_shared(user: dict) -> bool:
    return config.AUTH_MODE == "google" and user.get("is_demo", False) and user["user_id"] in USER_IDS


def scoped_pets(user: dict, pets: list[dict]) -> list[dict]:
    if not is_shared(user):
        return pets
    allowed = case_ids(user["user_id"])
    return [pet for pet in pets if pet["pet_id"] in allowed]


def provision(credentials: dict[str, tuple[bytes, bytes]]) -> dict[str, list[str]]:
    """Set the three passwords in one transaction, retaining their existing caregiver memberships."""
    if credentials.keys() != ACCOUNTS.keys():
        raise ValueError("Supply credentials for all three demo accounts.")
    linked = {}
    with tx() as c:
        for email, user_id in ACCOUNTS.items():
            cases = c.execute(
                """SELECT pet_id FROM pet_caregivers JOIN users USING (user_id)
                   WHERE user_id=%s AND is_demo AND NOT is_persona AND pet_id=ANY(%s)
                     AND status='active' AND (valid_until IS NULL OR valid_until > now())
                   ORDER BY pet_id""",
                (user_id, sorted(case_ids(user_id))),
            ).fetchall()
            if not cases:
                raise ValueError(f"No active seeded case for {email}. Load cases 01, 11 and 12 first.")
            salt, digest = credentials[email]
            saved = c.execute(
                """INSERT INTO password_credentials(username, email, user_id, salt, password_hash)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (username) DO UPDATE SET email=EXCLUDED.email, salt=EXCLUDED.salt,
                       password_hash=EXCLUDED.password_hash,
                       failures=0, attempt_until=NULL
                   WHERE password_credentials.user_id=EXCLUDED.user_id RETURNING user_id""",
                (email.split("@")[0], email, user_id, salt, digest),
            ).fetchone()
            if not saved:
                raise ValueError(f"The reserved email {email} belongs to another account.")
            linked[email] = [case["pet_id"] for case in cases]
    return linked
