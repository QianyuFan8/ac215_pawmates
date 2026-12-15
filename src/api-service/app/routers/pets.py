"""Profile, my pets, caregivers + invites, visit reports.

One person can have many pets (owner of some, editor or viewer of others), and each pet many caregivers.
Roles (app/access.py): viewer reads; editor also records notes and builds reports; owner also manages the
pet's caregivers. A pet has exactly one active owner.
"""
import hashlib
import re
import secrets
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import conditions, config, demo, llm, obs, photos, report, storage
from ..access import PetAccess, active, current_user, pet_role
from ..db import J, q, tx

router = APIRouter(prefix="/api")
viewer, editor, owner = Depends(pet_role("viewer")), Depends(pet_role("editor")), Depends(pet_role("owner"))
Me = Depends(current_user)


# ---------------- who am I, which pets ----------------
@router.get("/me", tags=["profile"])
def me(user: dict = Me):
    pets = q(f"""SELECT p.pet_id, p.name, p.species, p.breed, p.sex, p.birth_date, p.conditions, p.photo_id, c.role, c.relation,
                        c.valid_until
                 FROM pet_caregivers c JOIN pets p USING (pet_id)
                 WHERE c.user_id=%s AND {active('c')}
                 ORDER BY (c.role = 'owner') DESC, p.name""", (user["user_id"],))
    pets = demo.scoped_pets(user, pets)
    # what this deployment can actually do, so the UI offers only what works
    caps = {"voice": config.STT_BACKEND != "none", "llm": llm.available()}
    return {"user": user, "pets": pets, "capabilities": caps, "auth_mode": config.AUTH_MODE,
            "demo_login": config.AUTH_MODE == "google" and config.DEMO_LOGIN}


@router.get("/demo/users", tags=["profile"])
def demo_users():
    """The local development caregiver switcher."""
    if config.AUTH_MODE != "demo":
        raise HTTPException(404)
    return q(f"""SELECT u.user_id, u.display_name,
                        (SELECT count(*) FROM pet_caregivers c WHERE c.user_id=u.user_id AND {active('c')}) AS pets
                 FROM users u WHERE NOT u.is_persona AND u.user_id<>%s ORDER BY u.display_name""", (demo.LEGACY_USER_ID,))


# ---------------- pets ----------------
@router.get("/conditions", tags=["pets"])
def condition_list():
    """The conditions a pet can be given (one per condition pack)."""
    return [{"code": c, "name": p["condition"]} for c, p in sorted(conditions.packs().items(), key=lambda x: x[1]["condition"])
            if c != "COMMON"]


CarePlan = list[str]


def _care_plan(lines: list[str] | None) -> list[str]:
    """The vet's plan as the owner wrote it, one instruction per line: blank lines dropped, at most 12 lines of
    200 characters. The agent reads it to recognise this pet's drugs and routines in a note."""
    out = [ln.strip() for ln in (lines or []) if ln and ln.strip()]
    if len(out) > 12:
        raise HTTPException(422, "a care plan has at most 12 lines")
    if any(len(ln) > 200 for ln in out):
        raise HTTPException(422, "a care plan line has at most 200 characters")
    return out


def _condition_list(codes: list[str]) -> list[dict]:
    packs = conditions.packs()
    unknown = [c for c in codes if c not in packs or c == "COMMON"]
    if unknown:
        raise HTTPException(422, f"unknown condition code(s): {', '.join(unknown)}")
    return [{"name": packs[c]["condition"], "code": c} for c in conditions.codes_of(codes)]


def _conditions_from_names(names: list[str], existing: list[dict]) -> list[dict]:
    """A known condition (its pack name or code, any case) becomes the pack entry, or the pet's existing entry for it,
    so the vet's notes on it are kept; anything else is kept by name. Duplicates (same pack or name) count once."""
    if len(names) > 30:
        raise HTTPException(422, "a pet has at most 30 conditions")
    if any(len(n.strip()) > 80 for n in names):
        raise HTTPException(422, "a condition name has at most 80 characters")
    known = condition_list()
    by_code = {c["code"]: c for c in known}
    by_code.update({c["code"]: c for c in existing if c.get("code")})
    by_name = {c["name"].casefold(): by_code[c["code"]] for c in known}
    by_name.update({c["name"].strip().casefold(): c for c in existing if c.get("name")})
    for code, entry in by_code.items():
        by_name.setdefault(code.casefold(), entry)

    selected = {}
    for name in names:
        name = name.strip()
        if name:
            entry = by_name.get(name.casefold(), {"name": name})
            selected.setdefault(entry.get("code") or name.casefold(), entry)
    return list(selected.values())


class PetIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    species: str = "cat"
    breed: str | None = Field(None, max_length=80)
    # as the app writes it: "female (spayed)", "male (intact)", "female" (status unknown), "spayed or neutered" ...
    sex: str | None = Field(None, max_length=40)
    birth_date: date | None = None
    condition_codes: list[str] = []          # condition pack codes, e.g. ["FCKD", "FHTN"]
    condition_names: list[str] | None = None  # or names and codes, custom ones included (as PATCH takes them)
    care_plan: CarePlan = []                 # the vet's instructions, one per line


class PetPatch(BaseModel):
    """Only the fields sent are changed; null clears an optional one."""
    name: str | None = Field(None, min_length=1, max_length=60)
    breed: str | None = Field(None, max_length=80)
    sex: str | None = Field(None, max_length=40)
    birth_date: date | None = None
    condition_codes: list[str] | None = None
    condition_names: list[str] | None = None
    care_plan: CarePlan | None = None


@router.post("/pets", tags=["pets"], status_code=201)
def create_pet(body: PetIn, user: dict = Me):
    """Any user can add a pet; they become its owner."""
    if demo.is_shared(user):
        raise HTTPException(403, "Shared demo accounts can only use seeded cases.")
    conds = (_conditions_from_names(body.condition_names, []) if body.condition_names is not None
             else _condition_list(body.condition_codes))
    plan = _care_plan(body.care_plan)
    pid = "p_" + uuid.uuid4().hex[:10]
    with tx() as c:
        c.execute("""INSERT INTO pets(pet_id, owner_id, name, species, breed, sex, birth_date, conditions, care_plan)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                  (pid, user["user_id"], body.name.strip(), body.species, (body.breed or "").strip() or None,
                   (body.sex or "").strip() or None, body.birth_date, J(conds), J(plan)))
        c.execute("INSERT INTO pet_caregivers(pet_id, user_id, role, relation) VALUES (%s,%s,'owner','owner')",
                  (pid, user["user_id"]))
    return {"pet_id": pid, "name": body.name.strip(), "conditions": conds, "role": "owner"}


@router.get("/pets/{pet_id}", tags=["pets"])
def pet(acc: PetAccess = viewer):
    p = q("SELECT * FROM pets WHERE pet_id=%s", (acc.pet_id,), one=True)
    b = q("SELECT * FROM baseline_measurements WHERE pet_id=%s ORDER BY measured_on", (acc.pet_id,))
    return {"pet": p, "baselines": b, "role": acc.role, "relation": acc.relation, "caregivers": _caregivers(acc.pet_id),
            "protected": demo.protected_pet(acc.pet_id)}


@router.patch("/pets/{pet_id}", tags=["pets"])
def update_pet(body: PetPatch, acc: PetAccess = owner):
    """The owner edits the pet's details: name, breed, sex, birth date, conditions and the vet's care plan."""
    if demo.protected_pet(acc.pet_id):
        demo.refuse("the pet's details")
    sent = body.model_fields_set
    if "name" in sent and not (body.name or "").strip():
        raise HTTPException(422, "a pet needs a name")
    cols = {}
    if "name" in sent:
        cols["name"] = body.name.strip()
    for k in ("breed", "sex"):
        if k in sent:
            cols[k] = (getattr(body, k) or "").strip() or None
    if "birth_date" in sent:
        cols["birth_date"] = body.birth_date
    if "condition_codes" in sent or "condition_names" in sent:
        # a condition the pet keeps keeps its entry: the vet's notes on it (stage_note, diagnosed_on) are not
        # in the form, and rebuilding the list from the codes alone would drop them
        cur = q("SELECT conditions FROM pets WHERE pet_id=%s", (acc.pet_id,), one=True) or {}
        existing = [c for c in (cur.get("conditions") or []) if isinstance(c, dict)]
        if "condition_names" in sent:
            cols["conditions"] = J(_conditions_from_names(body.condition_names or [], existing))
        else:
            had = {c.get("code"): c for c in existing}
            cols["conditions"] = J([had.get(c["code"], c) for c in _condition_list(body.condition_codes or [])])
    if "care_plan" in sent:
        cols["care_plan"] = J(_care_plan(body.care_plan))
    if cols:
        q(f"UPDATE pets SET {', '.join(f'{k}=%s' for k in cols)} WHERE pet_id=%s", (*cols.values(), acc.pet_id))
    return q("SELECT * FROM pets WHERE pet_id=%s", (acc.pet_id,), one=True)


@router.post("/pets/{pet_id}/photo", tags=["pets"])
async def set_pet_photo(file: UploadFile = File(...), acc: PetAccess = editor):
    """The pet's profile photo (square-cropped). Uploading again replaces it; earlier ones stay stored."""
    if demo.protected_pet(acc.pet_id):
        demo.refuse("the pet's photo")
    row = photos.store(acc.pet_id, acc.user_id, await file.read(), kind="profile")
    q("UPDATE pets SET photo_id=%s WHERE pet_id=%s", (row["image_id"], acc.pet_id))
    obs.event("photo_upload", kind="profile", has_capture_time=bool(row["captured_at"]))
    return {"photo_id": row["image_id"]}


@router.delete("/pets/{pet_id}/photo", tags=["pets"], status_code=204)
def clear_pet_photo(acc: PetAccess = editor):
    """Back to the generated avatar (the app draws it from the pet's name and species)."""
    if demo.protected_pet(acc.pet_id):
        demo.refuse("the pet's photo")
    q("UPDATE pets SET photo_id=NULL WHERE pet_id=%s", (acc.pet_id,))
    return Response(status_code=204)


# ---------------- caregivers ----------------
def _caregivers(pet_id: str) -> list[dict]:
    """Active caregivers; `protected` marks the seeded members of a shared demo household (app/demo.py)."""
    locked = set(demo.seeded().get(pet_id, {})) if demo.protected_pet(pet_id) else set()
    rows = q("""SELECT c.user_id, u.display_name, c.role, c.relation, c.valid_until, c.created_at,
                        (c.valid_until IS NOT NULL AND c.valid_until <= now()) AS expired
                 FROM pet_caregivers c JOIN users u USING (user_id)
                 WHERE c.pet_id=%s AND c.status='active'
                 ORDER BY (c.role='owner') DESC, (c.role='editor') DESC, u.display_name""", (pet_id,))
    return [{**row, "shared_demo": row["user_id"] in demo.USER_IDS, "protected": row["user_id"] in locked} for row in rows]


@router.get("/pets/{pet_id}/caregivers", tags=["caregivers"])
def caregivers(acc: PetAccess = viewer):
    return _caregivers(acc.pet_id)


class CaregiverPatch(BaseModel):
    role: str | None = None                  # editor | viewer (ownership is not transferable here)
    relation: str | None = Field(None, max_length=60)
    valid_until: datetime | None = None      # send null to make the access permanent


@router.patch("/pets/{pet_id}/caregivers/{user_id}", tags=["caregivers"])
def update_caregiver(user_id: str, body: CaregiverPatch, acc: PetAccess = owner):
    if demo.is_shared(acc.user) and user_id in demo.USER_IDS:
        raise HTTPException(403, "Shared demo accounts cannot change a shared caregiver's access.")
    cur = q("SELECT role FROM pet_caregivers WHERE pet_id=%s AND user_id=%s AND status='active'",
            (acc.pet_id, user_id), one=True)
    if not cur:
        raise HTTPException(404, "not a caregiver of this pet")
    if cur["role"] == "owner":
        raise HTTPException(400, "the owner's own access cannot be changed")
    if demo.protected_member(acc.pet_id, user_id):
        demo.refuse("this caregiver's access")
    sets, args = [], []
    if body.role is not None:
        if body.role not in ("editor", "viewer"):
            raise HTTPException(422, "role must be editor or viewer")
        sets.append("role=%s"); args.append(body.role)
    if "relation" in body.model_fields_set:
        sets.append("relation=%s"); args.append(body.relation)
    if "valid_until" in body.model_fields_set:
        sets.append("valid_until=%s"); args.append(body.valid_until)
    if sets:
        q(f"UPDATE pet_caregivers SET {', '.join(sets)} WHERE pet_id=%s AND user_id=%s", (*args, acc.pet_id, user_id))
    obs.event("caregiver_update", pet_id=acc.pet_id, fields=sorted(body.model_fields_set))
    return next(c for c in _caregivers(acc.pet_id) if c["user_id"] == user_id)


@router.delete("/pets/{pet_id}/caregivers/{user_id}", tags=["caregivers"])
def remove_caregiver(user_id: str, acc: PetAccess = viewer):
    """The owner removes a caregiver; any caregiver but the owner can remove themself (leave)."""
    if demo.is_shared(acc.user) and user_id in demo.USER_IDS:
        raise HTTPException(403, "Shared demo accounts cannot remove shared caregivers.")
    if user_id != acc.user_id and acc.role != "owner":
        raise HTTPException(403, "only the owner can remove other caregivers")
    cur = q("SELECT role FROM pet_caregivers WHERE pet_id=%s AND user_id=%s AND status='active'",
            (acc.pet_id, user_id), one=True)
    if not cur:
        raise HTTPException(404, "not a caregiver of this pet")
    if cur["role"] == "owner":
        raise HTTPException(400, "the owner cannot be removed")
    if demo.protected_member(acc.pet_id, user_id):
        demo.refuse("its care team")
    # revoked, not deleted: their notes stay in the record with their name on them
    q("UPDATE pet_caregivers SET status='revoked' WHERE pet_id=%s AND user_id=%s", (acc.pet_id, user_id))
    obs.event("caregiver_remove", pet_id=acc.pet_id, self_leave=user_id == acc.user_id)
    return {"ok": True}


# ---------------- invites ----------------
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"     # no 0/O, 1/I: codes are read aloud and typed


def _norm_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def _sha(code: str) -> str:
    return hashlib.sha256(_norm_code(code).encode()).hexdigest()


class InviteIn(BaseModel):
    role: str = "editor"                      # editor | viewer
    relation: str | None = None               # "partner", "pet sitter" ...
    access_until: datetime | None = None      # temporary caregiver: access ends then
    expires_in_hours: int = Field(72, ge=1, le=24 * 30)


@router.post("/pets/{pet_id}/invites", tags=["caregivers"], status_code=201)
def create_invite(body: InviteIn, acc: PetAccess = owner):
    if body.role not in ("editor", "viewer"):
        raise HTTPException(422, "role must be editor or viewer")
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    code = f"{raw[:4]}-{raw[4:]}"
    iid = "inv_" + uuid.uuid4().hex[:10]
    expires = datetime.now(timezone.utc) + timedelta(hours=body.expires_in_hours)
    q("""INSERT INTO pet_invites(invite_id, pet_id, role, relation, code_sha256, created_by, access_until, expires_at)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
      (iid, acc.pet_id, body.role, body.relation, _sha(code), acc.user_id, body.access_until, expires))
    obs.event("invite_create", pet_id=acc.pet_id, role=body.role, temporary=body.access_until is not None)
    # the code is shown once; only its hash is stored
    return {"invite_id": iid, "code": code, "role": body.role, "relation": body.relation,
            "access_until": body.access_until, "expires_at": expires}


@router.get("/pets/{pet_id}/invites", tags=["caregivers"])
def list_invites(acc: PetAccess = owner):
    return q("""SELECT invite_id, role, relation, access_until, expires_at, created_at FROM pet_invites
                WHERE pet_id=%s AND accepted_by IS NULL AND NOT revoked AND expires_at > now()
                ORDER BY created_at DESC""", (acc.pet_id,))


@router.delete("/pets/{pet_id}/invites/{invite_id}", tags=["caregivers"])
def revoke_invite(invite_id: str, acc: PetAccess = owner):
    r = q("""UPDATE pet_invites SET revoked=true WHERE invite_id=%s AND pet_id=%s AND accepted_by IS NULL
             RETURNING invite_id""", (invite_id, acc.pet_id), one=True)
    if not r:
        raise HTTPException(404, "no open invite")
    return {"ok": True}


class AcceptIn(BaseModel):
    code: str


@router.post("/invites/accept", tags=["caregivers"])
def accept_invite(body: AcceptIn, user: dict = Me):
    if demo.is_shared(user):
        raise HTTPException(403, "Shared demo accounts cannot join other pets.")
    with tx() as c:
        inv = c.execute("""SELECT * FROM pet_invites WHERE code_sha256=%s AND accepted_by IS NULL AND NOT revoked
                           AND expires_at > now() FOR UPDATE""", (_sha(body.code),)).fetchone()
        if not inv:
            raise HTTPException(404, "This code is not valid or has expired. Ask the owner for a new one.")
        cur = c.execute(f"SELECT role FROM pet_caregivers WHERE pet_id=%s AND user_id=%s AND {active()}",
                        (inv["pet_id"], user["user_id"])).fetchone()
        if cur:
            raise HTTPException(409, f"You already care for this pet (as {cur['role']}).")
        # a removed or expired caregiver who is invited again gets the new role and end date
        c.execute("""INSERT INTO pet_caregivers(pet_id, user_id, role, relation, invited_by, valid_until)
                     VALUES (%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (pet_id, user_id) DO UPDATE SET role=EXCLUDED.role, relation=EXCLUDED.relation,
                       invited_by=EXCLUDED.invited_by, valid_until=EXCLUDED.valid_until, status='active',
                       created_at=now()""",
                  (inv["pet_id"], user["user_id"], inv["role"], inv["relation"], inv["created_by"], inv["access_until"]))
        c.execute("UPDATE pet_invites SET accepted_by=%s, accepted_at=now() WHERE invite_id=%s",
                  (user["user_id"], inv["invite_id"]))
        p = c.execute("SELECT pet_id, name FROM pets WHERE pet_id=%s", (inv["pet_id"],)).fetchone()
    obs.event("invite_accept", pet_id=p["pet_id"], role=inv["role"])
    return {"pet_id": p["pet_id"], "name": p["name"], "role": inv["role"], "relation": inv["relation"],
            "valid_until": inv["access_until"]}


# ---------------- visit report ----------------
class ReportIn(BaseModel):
    start: date
    end: date


@router.post("/pets/{pet_id}/reports", tags=["report"])
def make_report(body: ReportIn, acc: PetAccess = editor):
    """A report for the days from `start` to `end`, both included (one day when they are equal). A range that runs
    backwards is refused before anything is built or stored."""
    if body.start > body.end:
        raise HTTPException(422, "The start date must be on or before the end date.")
    t0 = time.time()
    r = report.build(acc.pet_id, body.start, body.end)
    obs.event("report", latency_ms=int((time.time() - t0) * 1000), days=(body.end - body.start).days + 1)
    return r


@router.get("/pets/{pet_id}/reports", tags=["report"])
def saved_reports(acc: PetAccess = viewer):
    """The saved reports, newest period first; `created_at` is when each one was generated."""
    return q("""SELECT report_id, period_start, period_end, created_at FROM reports
                WHERE pet_id=%s AND pdf_key IS NOT NULL ORDER BY period_end DESC, created_at DESC LIMIT 20""",
             (acc.pet_id,))


@router.get("/pets/{pet_id}/reports/{report_id}.pdf", tags=["report"])
def report_pdf(report_id: str, acc: PetAccess = viewer):
    r = q("""SELECT r.pdf_bucket, r.pdf_key, r.period_start, r.period_end, p.name
             FROM reports r JOIN pets p USING (pet_id) WHERE r.report_id=%s AND r.pet_id=%s""",
          (report_id, acc.pet_id), one=True)
    if not r:
        raise HTTPException(404, "no such report")
    # the file ends up in a vet's inbox or a downloads folder, so name it for a human, not for the database
    pet_name = re.sub(r"[^A-Za-z0-9]+", "-", r["name"]).strip("-") or "pet"
    filename = f"{pet_name}-visit-report-{r['period_start']:%Y-%m-%d}-to-{r['period_end']:%Y-%m-%d}.pdf"
    return Response(storage.get_bytes(r["pdf_bucket"], r["pdf_key"]), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
