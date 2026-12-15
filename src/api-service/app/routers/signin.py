"""Sign in / out (app/signin.py). Under AUTH_MODE=demo only /api/auth/config and logout do anything: the demo user
switcher picks the identity itself (bp_user cookie)."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from .. import config, obs, passwords, signin
from ..access import current_user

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


@router.post("/logout")
def sign_out(response: Response):
    signin.end_session(response)
    response.delete_cookie("bp_user", path="/")
    return {"ok": True}


class PasswordRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request: Request):
            _google_mode()
            if request.method in {"POST", "PUT"}:
                site = request.headers.get("sec-fetch-site")
                if site != "same-origin" and (site or request.headers.get("origin")):
                    raise HTTPException(403, "Password requests must come from BetterPaws.")
                if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
                    raise HTTPException(415, "Expected a JSON request.")
            try:
                response = await handler(request)
            except RequestValidationError:
                # Validation errors can include the original input, including passwords.
                raise HTTPException(422, "Check the email and password fields.") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


password_router = APIRouter(route_class=PasswordRoute)


class PasswordIn(BaseModel):
    email: str = Field(
        max_length=254,
        pattern=r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$",
    )
    password: str = Field(min_length=1, max_length=128)


class NewPassword(PasswordIn):
    password: str = Field(min_length=15, max_length=128)


@password_router.post("/password")
def sign_in_with_password(body: PasswordIn, response: Response):
    uid = passwords.authenticate(body.email.lower(), body.password)
    signin.start_session(response, uid, password=True)
    obs.event("sign_in", method="password", user_id=uid)
    return {"user_id": uid}


@password_router.post("/register", status_code=201)
def register_with_password(body: NewPassword, response: Response):
    uid = passwords.add(body.email.lower(), body.password)
    signin.start_session(response, uid)
    obs.event("sign_in", method="password_registration", user_id=uid)
    return {"user_id": uid}


@password_router.get("/password")
def password_status(user: dict = Depends(current_user)):
    can_add = not user["is_demo"]
    return {"email": passwords.email_for(user["user_id"]) if can_add else None, "can_add": can_add}


@password_router.put("/password", status_code=201)
def add_password(body: NewPassword, user: dict = Depends(current_user)):
    if user["is_demo"]:
        raise HTTPException(403, "Demo accounts cannot add a password.")
    email = body.email.lower()
    passwords.add(email, body.password, user["user_id"])
    return {"email": email}


router.include_router(password_router)
