"""Email and password credentials for BetterPaws accounts."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from threading import BoundedSemaphore

from fastapi import HTTPException
from psycopg.errors import LockNotAvailable

from . import config, demo
from .db import q, tx

_hash_slots = BoundedSemaphore(4)
_attempt_window = timedelta(minutes=15)
_max_failures = 10


def _hash(password: str, salt: bytes) -> bytes:
    try:
        raw = password.encode()
    except UnicodeEncodeError:
        raise HTTPException(422, "Check the password field.") from None
    if not _hash_slots.acquire(blocking=False):
        raise HTTPException(429, "Password sign-in is busy. Try again in a moment.", headers={"Retry-After": "1"})
    try:
        return hashlib.scrypt(raw, salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024)
    finally:
        _hash_slots.release()


def email_for(user_id: str) -> str | None:
    row = q("SELECT email, username FROM password_credentials WHERE user_id=%s", (user_id,), one=True)
    return (row["email"] or f'{row["username"]}@{demo.LEGACY_DOMAIN}') if row else None


def hash_new(password: str) -> tuple[bytes, bytes]:
    salt = secrets.token_bytes(16)
    return salt, _hash(password, salt)


def add(email: str, password: str, user_id: str | None = None) -> str:
    """Create a standalone account or add a credential to a previously authenticated account."""
    local, domain = email.split("@")
    if email in demo.ACCOUNTS or domain == demo.LEGACY_DOMAIN:
        raise HTTPException(409, "That email is reserved for an existing BetterPaws account.")
    if user_id and email_for(user_id):
        raise HTTPException(409, "This account already has a password.")
    salt, digest = hash_new(password)
    with tx() as c:
        if user_id is None:
            user_id = "u_" + secrets.token_hex(8)
            c.execute("INSERT INTO users(user_id, display_name) VALUES (%s,%s)", (user_id, local[:60]))
        saved = c.execute(
            """INSERT INTO password_credentials(username, email, user_id, salt, password_hash)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING user_id""",
            ("p_" + secrets.token_hex(12), email, user_id, salt, digest),
        ).fetchone()
        if not saved:
            raise HTTPException(409, "That email is unavailable or this account already has a password.")
    return user_id


def authenticate(email: str, password: str) -> str:
    local, domain = email.split("@")
    previous_username = local if email in demo.ACCOUNTS or domain == demo.LEGACY_DOMAIN else None
    try:
        with tx() as c:
            row = c.execute(
                """SELECT username, user_id, salt, password_hash, failures, attempt_until
                   FROM password_credentials JOIN users USING (user_id)
                   WHERE (password_credentials.email=%s OR
                          (password_credentials.email IS NULL AND username=%s))
                     AND NOT is_persona
                     AND (NOT is_demo OR (%s AND user_id=%s))
                   FOR UPDATE OF password_credentials NOWAIT""",
                (email, previous_username, config.DEMO_LOGIN, demo.ACCOUNTS.get(email)),
            ).fetchone()
            if row:
                username = row["username"]
                now = datetime.now(timezone.utc)
                until = row["attempt_until"]
                failures = row["failures"] if until and until > now else 0
                if failures >= _max_failures:
                    raise HTTPException(429, "Too many attempts. Try again later.",
                                        headers={"Retry-After": str(int((until - now).total_seconds()) + 1)})
                digest = _hash(password, row["salt"])
                if hmac.compare_digest(digest, row["password_hash"]):
                    c.execute("UPDATE password_credentials SET failures=0, attempt_until=NULL WHERE username=%s",
                              (username,))
                    return row["user_id"]
                until = until if failures else now + _attempt_window
                c.execute("UPDATE password_credentials SET failures=%s, attempt_until=%s WHERE username=%s",
                          (failures + 1, until, username))
    except LockNotAvailable as e:
        raise HTTPException(429, "Another sign-in is in progress. Try again in a moment.",
                            headers={"Retry-After": "1"}) from e
    if not row:
        _hash(password, bytes(16))  # use the same work factor for unknown emails
    raise HTTPException(401, "Incorrect email or password.")
