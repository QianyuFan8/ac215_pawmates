"""Sign in / out (app/signin.py). Under AUTH_MODE=demo only /api/auth/config and logout do anything: the demo user
switcher picks the identity itself (bp_user cookie)."""
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from .. import config, obs, signin

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _google_mode():
    if config.AUTH_MODE != "google":
        raise HTTPException(404, "sign-in is off on this deployment (AUTH_MODE=demo)")


@router.get("/config")
def auth_config():
    """What the sign-in page offers. Public: it is needed before anyone is signed in."""
    google = config.AUTH_MODE == "google"
    return {"mode": config.AUTH_MODE, "google_client_id": config.GOOGLE_CLIENT_ID if google else None,
            "demo_login": google and config.DEMO_LOGIN}


class GoogleIn(BaseModel):
    credential: str = Field(min_length=20, max_length=8000)      # the ID token from Google Identity Services


@router.post("/google")
def sign_in_with_google(body: GoogleIn, response: Response):
    _google_mode()
    info = signin.verify_google(body.credential)
    uid = signin.user_for_google(info)
    signin.start_session(response, uid)
    obs.event("sign_in", method="google", user_id=uid)
    return {"user_id": uid}


class DemoIn(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)


@router.post("/demo")
def sign_in_as_demo_user(body: DemoIn, response: Response):
    """Try the app as one of the seeded demo caregivers. Never a real (Google) account."""
    _google_mode()
    if not config.DEMO_LOGIN:
        raise HTTPException(404, "demo sign-in is off on this deployment")
    if not signin.demo_user(body.user_id):
        raise HTTPException(404, "no such demo user")
    signin.start_session(response, body.user_id)
    obs.event("sign_in", method="demo", user_id=body.user_id)
    return {"user_id": body.user_id}


@router.post("/logout")
def sign_out(response: Response):
    signin.end_session(response)
    response.delete_cookie("bp_user", path="/")
    return {"ok": True}
