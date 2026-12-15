"""Real sign-in (AUTH_MODE=google): Sign in with Google -> our own session cookie.

1. The web app shows Google's button (Google Identity Services). Google hands the browser an ID token (a JWT
   signed by Google, audience = our OAuth client id).
2. POST /api/auth/google sends it here; `verify_google` checks Google's signature, the audience, the issuer,
   the expiry and that the email is verified.
3. The Google account (its stable `sub`) maps to one users row (user_identities), created at the first sign-in.
4. We set `bp_session`: "<payload>.<HMAC-SHA256>", payload = {"u": user_id, "exp": unix time}, keyed with
   SESSION_SECRET. HttpOnly (page scripts cannot read it), Secure, SameSite=Lax (not sent on cross-site
   requests, so another site cannot post notes as you). The web app reaches the API through its own nginx
   (/api/), so the cookie is first-party and <audio>/PDF links carry it too.

Google's token is used once and never stored. Signing out deletes the cookie. Changing SESSION_SECRET signs
everyone out.

The shared demo uses the password sign-in flow. Its signed session records that a password was checked.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import HTTPException, Response

from . import config
from .db import q, tx

COOKIE = "bp_session"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _mac(body: str) -> bytes:
    if not config.SESSION_SECRET:
        raise RuntimeError("SESSION_SECRET is not set")
    return hmac.new(config.SESSION_SECRET.encode(), body.encode(), hashlib.sha256).digest()


def sign(user_id: str, now: float | None = None, *, password: bool = False) -> str:
    exp = int((now if now is not None else time.time()) + config.SESSION_DAYS * 86400)
    claims = {"u": user_id, "exp": exp}
    if password:
        claims["password"] = True
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    return f"{body}.{_b64(_mac(body))}"


def session_claims(token: str | None, now: float | None = None) -> dict | None:
    """The claims in a valid, unexpired session cookie."""
    if not token:
        return None
    try:
        body, mac = token.split(".")
        if not hmac.compare_digest(_unb64(mac), _mac(body)):
            return None
        s = json.loads(_unb64(body))
    except ValueError:                       # malformed: wrong shape, bad base64 (binascii.Error), bad JSON
        return None
    if not isinstance(s, dict) or not isinstance(s.get("u"), str):
        return None
    return s if s.get("exp", 0) > (now if now is not None else time.time()) else None


def session_user(token: str | None, now: float | None = None) -> str | None:
    claims = session_claims(token, now)
    return claims["u"] if claims else None


def start_session(resp: Response, user_id: str, *, password: bool = False) -> None:
    resp.set_cookie(COOKIE, sign(user_id, password=password), max_age=config.SESSION_DAYS * 86400, path="/", httponly=True,
                    secure=config.SESSION_COOKIE_SECURE, samesite="lax")


def end_session(resp: Response) -> None:
    resp.delete_cookie(COOKIE, path="/", httponly=True, secure=config.SESSION_COOKIE_SECURE, samesite="lax")


def verify_google(credential: str) -> dict:
    """Google's ID token -> its claims, or 401. Fetches Google's public signing keys (one request per sign-in)."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token
    try:
        info = id_token.verify_oauth2_token(credential, google_requests.Request(), config.GOOGLE_CLIENT_ID)
    except ValueError as e:                   # bad signature, wrong audience/issuer, expired, malformed
        raise HTTPException(401, f"Google sign-in failed: {e}") from e
    if not info.get("email_verified"):
        raise HTTPException(401, "Google sign-in failed: the account's email is not verified")
    return info


def user_for_google(info: dict) -> str:
    """The users row of this Google account; the first sign-in creates it (no pets: add one or join with a code)."""
    sub, email = info["sub"], info.get("email")
    hit = q("""UPDATE user_identities SET last_login_at=now(), email=%s
               WHERE provider='google' AND subject=%s RETURNING user_id""", (email, sub), one=True)
    if hit:
        return hit["user_id"]
    uid = "u_" + secrets.token_hex(8)
    name = (info.get("given_name") or info.get("name") or (email or "").split("@")[0] or "New user").strip()[:60]
    with tx() as c:
        c.execute("INSERT INTO users(user_id, display_name, email) VALUES (%s,%s,%s)", (uid, name, email))
        won = c.execute("""INSERT INTO user_identities(provider, subject, user_id, email) VALUES ('google',%s,%s,%s)
                           ON CONFLICT DO NOTHING RETURNING user_id""", (sub, uid, email)).fetchone()
        if not won:                           # the same first sign-in in two tabs at once: the other one won
            c.execute("DELETE FROM users WHERE user_id=%s", (uid,))
    if won:
        return uid
    return q("SELECT user_id FROM user_identities WHERE provider='google' AND subject=%s", (sub,), one=True)["user_id"]


def check_config() -> None:
    """Refuse to start half-configured: a google deployment without its client id or session key."""
    if config.AUTH_MODE not in ("demo", "google"):
        raise RuntimeError(f"AUTH_MODE must be demo or google, not {config.AUTH_MODE!r}")
    if config.AUTH_MODE == "google":
        missing = [k for k in ("GOOGLE_CLIENT_ID", "SESSION_SECRET") if not getattr(config, k)]
        if missing:
            raise RuntimeError(f"AUTH_MODE=google needs {', '.join(missing)}")
        if len(config.SESSION_SECRET) < 32:
            raise RuntimeError("SESSION_SECRET must be at least 32 characters")
