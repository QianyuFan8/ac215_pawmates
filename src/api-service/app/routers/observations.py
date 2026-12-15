"""Record & Confirm endpoints. Every route is scoped to one pet: /api/pets/{pet_id}/...
Read routes need viewer access, recording needs editor, see app/access.py."""
import logging
import re
import time
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import AwareDatetime, BaseModel, Field, FiniteFloat, StrictBool, StrictInt, StrictStr

from .. import config, demo, obs, photos, storage, stt
from ..access import PetAccess, active, can_resolve, check, pet_role
from ..agent import extract, pipeline
from ..agent.pg_store import PgStore
from ..db import J, q, tx

router = APIRouter(prefix="/api/pets/{pet_id}", tags=["record"])
store = PgStore()
viewer, editor = Depends(pet_role("viewer")), Depends(pet_role("editor"))


def save_message(message_id, pet_id, submitted_at, modality, transcript, audio_id=None, reply_to=None,
                 asr_model=None, asr_conf=None, user_id=None):
    if not user_id:
        raise ValueError("a message needs its author")
    q("""INSERT INTO messages(message_id, pet_id, user_id, submitted_at, modality, audio_id, transcript, asr_model,
         asr_confidence, reply_to, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'transcribed')""",
      (message_id, pet_id, user_id, submitted_at, modality, audio_id, transcript, asr_model, asr_conf, reply_to))


def store_audio(message_id, pet_id, submitted_at, data: bytes, duration=None, sr=None, content_type="audio/wav") -> str:
    ext = {"audio/wav": "wav", "audio/x-wav": "wav", "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"}.get(
        content_type.split(";")[0], "bin")
    key = storage.audio_key(pet_id, message_id, submitted_at, ext)
    sha = storage.put_bytes(config.GCS_BUCKET_AUDIO, key, data, content_type, {"pet_id": pet_id, "message_id": message_id})
    aid = "au_" + message_id
    q("""INSERT INTO audio_files(audio_id, bucket, object_key, content_type, sha256, duration_s, sample_rate, size_bytes)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (aid, config.GCS_BUCKET_AUDIO, key, content_type.split(";")[0], sha, duration, sr, len(data)))
    return aid, storage.uri(config.GCS_BUCKET_AUDIO, key)


def run_agent(message_id, pet_id, transcript, submitted_at, reply_to, modality="text", user_id=None, author_name=None):
    t0 = time.time()
    res = pipeline.process_message(store, {"message_id": message_id, "pet_id": pet_id, "transcript": transcript,
                                           "submitted_at": submitted_at, "reply_to": reply_to, "user_id": user_id,
                                           "author_name": author_name})
    q("UPDATE messages SET status=%s WHERE message_id=%s", (res["status"], message_id))
    x = res.pop("extraction", None) or {}
    extractor = "rules_fallback" if x.get("_fallback_reason") else "llm" if "_meta" in x else "rules"
    obs.event("observation", modality=modality, status=res["status"], extractor=extractor, reply=bool(reply_to),
              items=len(res.get("items", [])), latency_ms=int((time.time() - t0) * 1000))
    for it in res.get("items", []):   # one line per decision: the agent_decisions metric counts them by type
        obs.event("agent_decision", decision=it.get("decision"), extractor=extractor)
    return res


def stt_phrases(acc: PetAccess) -> list[str]:
    """Speech hints for this caller: the names of the pets they care for (a name the recognizer does not know
    comes out as "me me" or "Oliver's" -> "all of us") and their conditions, on top of the care vocabulary."""
    rows = q(f"""SELECT p.pet_id, p.name, p.conditions FROM pet_caregivers c JOIN pets p USING (pet_id)
                 WHERE c.user_id=%s AND {active('c')}""", (acc.user_id,))
    rows = demo.scoped_pets(acc.user, rows)
    out = [r["name"] for r in rows] + [c["name"] for r in rows for c in r["conditions"] or [] if c.get("name")]
    return list(dict.fromkeys(config.STT_PHRASES + out))


def other_pet_mentioned(acc: PetAccess, transcript: str) -> dict | None:
    """A note recorded for this pet that names another pet the caller records for, and not this one, was probably
    meant for that pet ("Oliver threw up" while Mimi is selected). None when it names this pet or no other."""
    pets = q(f"""SELECT p.pet_id, p.name FROM pet_caregivers c JOIN pets p USING (pet_id)
                 WHERE c.user_id=%s AND c.role IN ('owner','editor') AND {active('c')}""", (acc.user_id,))
    pets = demo.scoped_pets(acc.user, pets)
    said = lambda name: re.search(rf"\b{re.escape(name)}\b", transcript, re.IGNORECASE)  # noqa: E731
    if any(p["pet_id"] == acc.pet_id and said(p["name"]) for p in pets):
        return None
    return next(({"pet_id": p["pet_id"], "name": p["name"]} for p in pets
                 if p["pet_id"] != acc.pet_id and said(p["name"])), None)


def _hold_for_wrong_pet(acc: PetAccess, mid: str, transcript: str) -> dict | None:
    """The note is saved but not processed: the caller picks the pet (POST .../messages/{mid}/process)."""
    other = other_pet_mentioned(acc, transcript)
    if not other:
        return None
    this = q("SELECT name FROM pets WHERE pet_id=%s", (acc.pet_id,), one=True)["name"]
    obs.event("wrong_pet_hold", pet_id=acc.pet_id)
    return {"message_id": mid, "status": "wrong_pet", "items": [], "other_pet": other, "this_pet": this,
            "question": f"This note mentions {other['name']}. Record it for {other['name']} instead of {this}?",
            "options": [{"choice": "other_pet", "label": f"Record for {other['name']}"},
                        {"choice": "this_pet", "label": f"Keep it for {this}"}]}


def _check_reply_to(pet_id: str, reply_to: str | None):
    """A clarification answer must answer a note about the same pet."""
    if reply_to and not q("SELECT 1 FROM messages WHERE message_id=%s AND pet_id=%s", (reply_to, pet_id), one=True):
        raise HTTPException(404, "reply_to message not found for this pet")


@router.post("/observations/audio")
async def post_audio(file: UploadFile = File(...), reply_to: str | None = Form(None),
                     photo_ids: str | None = Form(None), acc: PetAccess = editor):
    _check_reply_to(acc.pet_id, reply_to)
    pids = photos.check_attachable(acc.pet_id, acc.user_id, (photo_ids or "").split(","))
    data = await file.read()
    mid = "msg_" + uuid.uuid4().hex[:8]
    now = datetime.now(config.TZ)
    if config.STT_BACKEND == "none":
        # the default in .env.example: the feature exists but this deployment has no speech backend
        raise HTTPException(503, "Voice notes are turned off in this deployment (STT_BACKEND=none). "
                                 "Type the note instead.")
    aid, uri = store_audio(mid, acc.pet_id, now, data, content_type=file.content_type or "audio/wav")  # 1. raw audio -> Cloud Storage
    t0 = time.time()
    try:
        asr = stt.transcribe(data, uri, phrases=stt_phrases(acc))                                        # 2. Google Speech-to-Text v2
    except Exception as e:
        obs.event("stt", logging.ERROR, outcome="error", error=type(e).__name__, bytes=len(data))
        raise HTTPException(502, f"Speech-to-Text failed ({type(e).__name__}). Type the note instead.")
    obs.event("stt", outcome="ok", latency_ms=int((time.time() - t0) * 1000), bytes=len(data),
              confidence=asr.get("confidence"), low_confidence_words=len(asr.get("low_confidence_words", [])))
    save_message(mid, acc.pet_id, now, "audio", asr["text"], aid, reply_to, asr.get("model"), asr.get("confidence"),
                 user_id=acc.user_id)
    photos.attach(mid, acc.pet_id, acc.user_id, pids)
    head = {"transcript": asr["text"], "low_confidence_words": asr.get("low_confidence_words", []), "photos": pids}
    held = None if reply_to else _hold_for_wrong_pet(acc, mid, asr["text"])
    if held:
        return {**head, **held}
    return {**head, **run_agent(mid, acc.pet_id, asr["text"], now, reply_to, modality="audio", user_id=acc.user_id,
                       author_name=acc.user["display_name"])}


class TextIn(BaseModel):
    text: str
    reply_to: str | None = None
    photo_ids: list[str] = []         # staged photos (POST /photos) to send with this note


@router.post("/observations/text")
def post_text(body: TextIn, acc: PetAccess = editor):
    _check_reply_to(acc.pet_id, body.reply_to)
    pids = photos.check_attachable(acc.pet_id, acc.user_id, body.photo_ids)
    mid = "msg_" + uuid.uuid4().hex[:8]
    now = datetime.now(config.TZ)
    save_message(mid, acc.pet_id, now, "text", body.text, reply_to=body.reply_to, user_id=acc.user_id)
    photos.attach(mid, acc.pet_id, acc.user_id, pids)
    held = None if body.reply_to else _hold_for_wrong_pet(acc, mid, body.text)
    if held:
        return {"transcript": body.text, "photos": pids, **held}
    return {"transcript": body.text, "photos": pids, **run_agent(mid, acc.pet_id, body.text, now, body.reply_to, user_id=acc.user_id,
                                                    author_name=acc.user["display_name"])}


class ProcessIn(BaseModel):
    to_pet_id: str | None = None      # move the note to this pet first (the caller must be able to record for it)


@router.post("/messages/{message_id}/process")
def process_held(message_id: str, body: ProcessIn, acc: PetAccess = editor):
    """Run the agent on a note that was held (status "wrong_pet"), for this pet or, with to_pet_id, for another one.
    The note's audio stays where it was stored; only the message row moves."""
    m = q("""SELECT message_id, user_id, submitted_at, transcript, modality, status FROM messages
             WHERE message_id=%s AND pet_id=%s""", (message_id, acc.pet_id), one=True)
    if not m or m["user_id"] != acc.user_id:
        raise HTTPException(404, "message not found")
    if m["status"] != "transcribed":
        raise HTTPException(409, "this note was already processed")
    target = acc
    if body.to_pet_id and body.to_pet_id != acc.pet_id:
        target = check(body.to_pet_id, acc.user, "editor")
        q("UPDATE messages SET pet_id=%s, reply_to=NULL WHERE message_id=%s", (target.pet_id, message_id))
        q("UPDATE image_files SET pet_id=%s WHERE message_id=%s", (target.pet_id, message_id))   # photos go with it
    obs.event("wrong_pet_resolved", moved=target is not acc)
    return {"transcript": m["transcript"], "pet_id": target.pet_id,
            **run_agent(message_id, target.pet_id, m["transcript"], m["submitted_at"], None, modality=m["modality"],
                        user_id=acc.user_id, author_name=acc.user["display_name"])}


class Resolve(BaseModel):
    choice: str  # confirm | discard | keep_existing | use_new | mark_uncertain


@router.post("/pending/{pending_id}")
def resolve(pending_id: int, body: Resolve, acc: PetAccess = editor):
    p = store.get_pending(pending_id)
    if not p or p["state"] != "open" or p.get("pet_id") != acc.pet_id:
        raise HTTPException(404, "no open pending action")
    m = q("SELECT message_id, pet_id, user_id FROM messages WHERE message_id=%s", (p["message_id"],), one=True)
    if not can_resolve(acc, p, m["user_id"]):
        raise HTTPException(403, "this item is waiting for another caregiver")
    try:
        res = pipeline.resolve_pending(store, pending_id, body.choice,
                                       {"message_id": m["message_id"], "pet_id": m["pet_id"], "user_id": acc.user_id})
    except pipeline.AlreadyResolved:
        raise HTTPException(409, "Another caregiver already answered this.")
    except pipeline.StaleProposal as e:
        # another caregiver changed the event after this proposal was made: applying it would overwrite their
        # change with a diff computed against the old version. Discarding (or keeping the event) still works.
        raise HTTPException(409, str(e))
    q("UPDATE pending_actions SET resolved_by=%s WHERE pending_id=%s", (acc.user_id, pending_id))
    return res


@router.get("/pending")
def list_pending(acc: PetAccess = viewer):
    rows = q("""SELECT p.pending_id, p.message_id, p.kind, p.decision, p.question, p.options, p.candidate,
                       p.assignees, p.target_event_id, p.target_version, m.transcript, m.submitted_at, m.user_id AS author_id,
                       u.display_name AS author,
                       (SELECT array_agg(a.display_name ORDER BY a.display_name) FROM users a
                        WHERE a.user_id = ANY(p.assignees)) AS assignee_names
                FROM pending_actions p JOIN messages m USING (message_id) JOIN users u ON u.user_id = m.user_id
                WHERE p.pet_id=%s AND p.state='open' ORDER BY p.pending_id""", (acc.pet_id,))
    photos_by_message = photos.by_message([r["message_id"] for r in rows])
    for r in rows:
        r["photos"] = [photo["image_id"] for photo in photos_by_message.get(r["message_id"], [])]
        r["can_resolve"] = can_resolve(acc, r, r["author_id"])
    return rows


@router.get("/timeline")
def timeline(limit: int = 50, offset: int = 0, start: AwareDatetime | None = None,
             end: AwareDatetime | None = None, acc: PetAccess = viewer):
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "end must be after start")
    return q("""SELECT e.event_id, e.event_type, e.occurred_start, e.occurred_end, e.time_certainty, e.time_text,
                       e.attributes, e.uncertain_fields, e.current_version,
                       json_agg(json_build_object('message_id', ev.message_id, 'relation', ev.relation,
                                                  'user_id', m.user_id, 'author', u.display_name)
                                ORDER BY (ev.message_id = note_edit.source_message_id) DESC NULLS LAST,
                                         m.submitted_at, m.message_id) AS evidence,
                       COALESCE((SELECT json_agg(i.image_id ORDER BY i.uploaded_at, i.image_id)
                                 FROM event_evidence ev2 JOIN image_files i ON i.message_id = ev2.message_id
                                 WHERE ev2.event_id = e.event_id), '[]') AS photos
                FROM events e JOIN event_evidence ev USING (event_id)
                     JOIN messages m ON m.message_id = ev.message_id JOIN users u ON u.user_id = m.user_id
                     LEFT JOIN LATERAL (
                         SELECT v.source_message_id FROM event_versions v
                         WHERE v.event_id=e.event_id AND 'transcript'=ANY(v.changed_fields)
                         ORDER BY v.version DESC LIMIT 1
                     ) note_edit ON true
                WHERE e.pet_id=%s AND e.status='confirmed'
                  AND (%s::timestamptz IS NULL OR e.occurred_start >= %s::timestamptz)
                  AND (%s::timestamptz IS NULL OR e.occurred_start < %s::timestamptz)
                GROUP BY e.event_id ORDER BY e.occurred_start DESC, e.event_id DESC LIMIT %s OFFSET %s""",
             (acc.pet_id, start, start, end, end, limit, offset))


DERIVED_FIELDS = {"compared_to", "change_lb", "change_pct"}
RecordValue = StrictStr | StrictBool | StrictInt | FiniteFloat | None


class EventPatch(BaseModel):
    version: int = Field(ge=1)
    occurred_start: AwareDatetime | None = None
    time_certainty: Literal["exact", "day"] = "exact"
    attributes: dict[str, RecordValue] = Field(default_factory=dict)


def _locked_saved_event(conn, acc, event_id, version):
    row = conn.execute("""SELECT * FROM events WHERE pet_id=%s AND event_id=%s AND status='confirmed' FOR UPDATE""",
                       (acc.pet_id, event_id)).fetchone()
    if row is None:
        raise HTTPException(404, "saved record not found")
    if row["current_version"] != version:
        raise HTTPException(409, "This record has changed. Open it again to see the latest version.")
    return row


def _save_manual_version(conn, acc, row, change_type, fields, source_message_id=None):
    snapshot = {k: v.isoformat() if isinstance(v, datetime) else v
                for k, v in row.items() if k not in ("created_at", "updated_at", "current_version")}
    snapshot["version"] = row["current_version"]
    conn.execute("""INSERT INTO event_versions(event_id, version, snapshot, change_type, changed_fields, changed_by,
                                                source_message_id)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                 (row["event_id"], row["current_version"], J(snapshot), change_type, fields, acc.user_id,
                  source_message_id))


@router.patch("/events/{event_id}")
def edit_saved_event(event_id: str, body: EventPatch, acc: PetAccess = editor):
    with store.pet_lock(acc.pet_id), tx() as conn:
        row = _locked_saved_event(conn, acc, event_id, body.version)
        attrs = dict(row["attributes"])
        uncertain = set(row["uncertain_fields"] or [])
        changed = set()
        for key, value in body.attributes.items():
            old = attrs.get(key)
            if key not in attrs or key in DERIVED_FIELDS or key.endswith("_alternatives") or isinstance(old, (dict, list)):
                raise HTTPException(422, f"field cannot be edited: {key}")
            if value is not None and old is not None:
                expected = (int, float) if type(old) in (int, float) else (type(old),)
                if type(value) not in expected:
                    raise HTTPException(422, f"invalid value for {key}")
            path = f"attributes.{key}"
            if old != value or path in uncertain:
                changed.add(path)
                uncertain.discard(path)
                attrs.pop(f"{key}_alternatives", None)
                if value is None:
                    attrs.pop(key)
                else:
                    attrs[key] = value

        start, end = row["occurred_start"], row["occurred_end"]
        certainty, time_text = row["time_certainty"], row["time_text"]
        if body.occurred_start is not None:
            start, end, certainty, time_text = body.occurred_start, None, body.time_certainty, None
            for field, value in {"occurred_start": start, "occurred_end": end, "time_certainty": certainty,
                                 "time_text": time_text}.items():
                if row[field] != value or field in uncertain:
                    changed.add(field)
                uncertain.discard(field)
            if "time_alternatives" in attrs:
                attrs.pop("time_alternatives")
                changed.add("attributes.time_alternatives")
        if row["event_type"] == "weight" and changed & {"occurred_start", "attributes.value", "attributes.unit"}:
            for key in DERIVED_FIELDS & attrs.keys():
                attrs.pop(key)
                changed.add(f"attributes.{key}")
        if changed:
            row = conn.execute("""UPDATE events SET occurred_start=%s, occurred_end=%s, time_certainty=%s, time_text=%s,
                                      attributes=%s, uncertain_fields=%s, current_version=current_version+1, updated_at=now()
                                  WHERE event_id=%s RETURNING *""",
                               (start, end, certainty, time_text, J(attrs), sorted(uncertain), event_id)).fetchone()
            _save_manual_version(conn, acc, row, "correction", sorted(changed))
        return row


class NotePatch(BaseModel):
    version: int = Field(ge=1)
    transcript: str = Field(min_length=1)


def _saved_note(event_id, pet_id):
    row = q("""SELECT e.event_type, e.current_version AS version, m.transcript,
                      COALESCE(original.submitted_at, m.submitted_at) AS reference_time
               FROM events e JOIN event_evidence ee ON ee.event_id=e.event_id
               JOIN messages m ON m.message_id=ee.message_id AND m.pet_id=e.pet_id
               LEFT JOIN event_versions created ON created.event_id=e.event_id AND created.version=1
               LEFT JOIN messages original ON original.message_id=created.source_message_id
               LEFT JOIN LATERAL (
                   SELECT v.source_message_id FROM event_versions v
                   WHERE v.event_id=e.event_id AND 'transcript'=ANY(v.changed_fields)
                   ORDER BY v.version DESC LIMIT 1
               ) note_edit ON true
               WHERE e.event_id=%s AND e.pet_id=%s AND e.status='confirmed'
               ORDER BY (m.message_id=note_edit.source_message_id) DESC NULLS LAST,
                        (m.message_id=created.source_message_id) DESC NULLS LAST,
                        (ee.relation='new') DESC, m.submitted_at, m.message_id LIMIT 1""", (event_id, pet_id), one=True)
    if row is None:
        raise HTTPException(404, "saved record note not found")
    return row


@router.get("/events/{event_id}/note")
def saved_event_note(event_id: str, acc: PetAccess = editor):
    note = _saved_note(event_id, acc.pet_id)
    return {"transcript": note["transcript"], "version": note["version"]}


def _apply_note_fields(row, previous, candidate):
    if not candidate:
        return row, []
    attrs = dict(row["attributes"])
    previous_attrs = (previous or {}).get("attributes") or {}
    revised_attrs = candidate.get("attributes") or {}
    updated = {}
    uncertain = set(row["uncertain_fields"] or [])
    for key, value in revised_attrs.items():
        if value is not None and value != previous_attrs.get(key):
            attrs[key] = value
            attrs.pop(f"{key}_alternatives", None)
            uncertain.discard(f"attributes.{key}")
    certainty = candidate.get("time_certainty")
    time_fields = ("occurred_start", "occurred_end", "time_certainty", "time_text")
    changed_time = any(candidate.get(field) != (previous or {}).get(field) for field in time_fields)
    if changed_time and certainty in ("exact", "approx", "part_of_day", "window", "day") and candidate.get("time_text") != "(reported time)":
        try:
            start = datetime.fromisoformat(candidate["occurred_start"])
            end = datetime.fromisoformat(candidate["occurred_end"]) if candidate.get("occurred_end") else None
        except (ValueError, TypeError, KeyError):
            start = end = None
        if start and start.utcoffset() is not None and (end is None or (end.utcoffset() is not None and end >= start)):
            updated.update(occurred_start=start, occurred_end=end, time_certainty=certainty, time_text=candidate.get("time_text"))
            uncertain = {field for field in uncertain if field.startswith("attributes.")}
            attrs.pop("time_alternatives", None)
    if row["event_type"] == "weight" and (
        any(attrs.get(key) != row["attributes"].get(key) for key in ("value", "unit"))
        or updated.get("occurred_start", row["occurred_start"]) != row["occurred_start"]
    ):
        for key in DERIVED_FIELDS:
            attrs.pop(key, None)
    updated["uncertain_fields"] = sorted(uncertain)
    changed = {key: value for key, value in updated.items() if row[key] != value}
    fields = list(changed)
    if attrs != row["attributes"]:
        changed["attributes"] = attrs
        fields.extend(f"attributes.{key}" for key in attrs.keys() | row["attributes"].keys()
                      if attrs.get(key) != row["attributes"].get(key))
    return {**row, **changed}, fields


def _matching_note_candidate(text, note, conditions, care_plan):
    parsed = extract.extract_rules(text, note["reference_time"].astimezone(config.TZ),
                                   conditions=conditions, care_plan=care_plan)
    matching = [c for c in parsed["candidates"] if c.get("event_type") == note["event_type"]]
    return matching[0] if len(matching) == 1 else None


@router.patch("/events/{event_id}/note")
def edit_saved_event_note(event_id: str, body: NotePatch, acc: PetAccess = editor):
    text = body.transcript.strip()
    if not text:
        raise HTTPException(422, "Enter the text of the note.")
    original = _saved_note(event_id, acc.pet_id)
    if original["version"] != body.version:
        raise HTTPException(409, "This record has changed. Open it again to see the latest version.")
    if text == original["transcript"].strip():
        return {"version": body.version, "transcript": original["transcript"]}
    conditions, care_plan = store.conditions(acc.pet_id), store.care_plan(acc.pet_id)
    previous = _matching_note_candidate(original["transcript"], original, conditions, care_plan)
    candidate = _matching_note_candidate(text, original, conditions, care_plan)
    with store.pet_lock(acc.pet_id), tx() as conn:
        row = _locked_saved_event(conn, acc, event_id, body.version)
        revised, fields = _apply_note_fields(row, previous, candidate)
        mid = "msg_" + uuid.uuid4().hex[:10]
        conn.execute("""INSERT INTO messages(message_id, pet_id, user_id, submitted_at, modality, transcript, status)
                        VALUES (%s,%s,%s,now(),'text',%s,'done')""", (mid, acc.pet_id, acc.user_id, text))
        conn.execute("""INSERT INTO event_evidence(event_id, message_id, relation, quote)
                        VALUES (%s,%s,'correction',%s)""", (event_id, mid, text))
        row = conn.execute("""UPDATE events SET occurred_start=%s, occurred_end=%s, time_certainty=%s,
                                  time_text=%s, attributes=%s, uncertain_fields=%s, current_version=current_version+1,
                                  updated_at=now() WHERE event_id=%s RETURNING *""",
                           (revised["occurred_start"], revised["occurred_end"], revised["time_certainty"],
                            revised["time_text"], J(revised["attributes"]),
                            revised["uncertain_fields"], event_id)).fetchone()
        _save_manual_version(conn, acc, row, "correction", sorted(["transcript", *fields]), mid)
    return {"version": row["current_version"], "transcript": text}


@router.delete("/events/{event_id}", status_code=204)
def delete_saved_event(event_id: str, version: int, acc: PetAccess = editor):
    with store.pet_lock(acc.pet_id), tx() as conn:
        _locked_saved_event(conn, acc, event_id, version)
        row = conn.execute("""UPDATE events SET status='retracted', current_version=current_version+1, updated_at=now()
                              WHERE event_id=%s RETURNING *""", (event_id,)).fetchone()
        _save_manual_version(conn, acc, row, "retract", ["status"])
        conn.execute("""UPDATE pending_actions SET state='dismissed', resolved_at=now(), resolved_by=%s, resolution=%s
                        WHERE pet_id=%s AND target_event_id=%s AND state='open'""",
                     (acc.user_id, J({"choice": "record_deleted"}), acc.pet_id, event_id))


@router.get("/events/{event_id}/versions")
def versions(event_id: str, acc: PetAccess = viewer):
    rows = q("""SELECT v.*, u.display_name AS changed_by_name FROM event_versions v JOIN events e USING (event_id)
                LEFT JOIN users u ON u.user_id = v.changed_by
                WHERE v.event_id=%s AND e.pet_id=%s ORDER BY v.version""", (event_id, acc.pet_id))
    if not rows:
        raise HTTPException(404, "event not found")
    return rows


@router.get("/messages")
def messages(limit: int = 50, acc: PetAccess = viewer):
    return q("""SELECT m.message_id, m.submitted_at, m.modality, m.transcript, m.status, m.reply_to, a.object_key,
                       m.user_id, u.display_name AS author,
                       COALESCE((SELECT json_agg(i.image_id ORDER BY i.uploaded_at, i.image_id) FROM image_files i
                                 WHERE i.message_id = m.message_id), '[]') AS photos
                FROM messages m LEFT JOIN audio_files a USING (audio_id) JOIN users u ON u.user_id = m.user_id
                WHERE m.pet_id=%s ORDER BY m.submitted_at DESC LIMIT %s""", (acc.pet_id, limit))


@router.get("/messages/{message_id}")
def message(message_id: str, acc: PetAccess = viewer):
    """One message for the evidence view: who said what, when, and whether there is audio to play."""
    r = q("""SELECT m.message_id, m.submitted_at, m.modality, m.transcript, m.status, m.reply_to,
                    m.audio_id IS NOT NULL AS has_audio, m.user_id, u.display_name AS author, c.relation,
                    COALESCE((SELECT json_agg(i.image_id ORDER BY i.uploaded_at, i.image_id) FROM image_files i
                                 WHERE i.message_id = m.message_id), '[]') AS photos
             FROM messages m JOIN users u ON u.user_id = m.user_id
                  LEFT JOIN pet_caregivers c ON c.pet_id = m.pet_id AND c.user_id = m.user_id
             WHERE m.message_id=%s AND m.pet_id=%s""", (message_id, acc.pet_id), one=True)
    if not r:
        raise HTTPException(404, "message not found")
    if r["reply_to"]:
        prev = q("SELECT transcript FROM messages WHERE message_id=%s AND pet_id=%s", (r["reply_to"], acc.pet_id), one=True)
        r["reply_to_transcript"] = prev["transcript"] if prev else None
    return r


@router.get("/messages/{message_id}/audio")
def message_audio(message_id: str, acc: PetAccess = viewer):
    """Streams the raw note from Cloud Storage through the API (buckets stay private, no signed URLs needed)."""
    r = q("""SELECT a.bucket, a.object_key, a.content_type FROM messages m JOIN audio_files a USING (audio_id)
             WHERE m.message_id=%s AND m.pet_id=%s""", (message_id, acc.pet_id), one=True)
    if not r:
        raise HTTPException(404)
    return Response(storage.get_bytes(r["bucket"], r["object_key"]), media_type=r["content_type"])


# ---------------- photos ----------------
@router.post("/photos", status_code=201)
async def upload_photo(file: UploadFile = File(...), acc: PetAccess = editor):
    """Stage a photo: stored now, attached when the note it goes with is sent (photo_ids on /observations/*)."""
    row = photos.store(acc.pet_id, acc.user_id, await file.read())
    obs.event("photo_upload", kind="observation", has_capture_time=bool(row["captured_at"]))
    return row


@router.get("/photos/{image_id}")
def get_photo(image_id: str, size: str = "full", acc: PetAccess = viewer):
    """Streams a photo or its thumbnail through the API (buckets stay private, no signed URLs). Stored photos
    never change, so the browser may keep them for a day."""
    r = q("SELECT bucket, object_key, thumb_key FROM image_files WHERE image_id=%s AND pet_id=%s",
          (image_id, acc.pet_id), one=True)
    if not r:
        raise HTTPException(404, "photo not found")
    key = r["thumb_key"] if size == "thumb" else r["object_key"]
    return Response(storage.get_bytes(r["bucket"], key), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/photos/{image_id}", status_code=204)
def delete_photo(image_id: str, acc: PetAccess = editor):
    """Remove a staged photo before it is sent. A photo already sent with a note is evidence and stays."""
    r = q("""DELETE FROM image_files WHERE image_id=%s AND pet_id=%s AND uploaded_by=%s AND message_id IS NULL
             AND kind='observation' RETURNING image_id""", (image_id, acc.pet_id, acc.user_id), one=True)
    if not r:
        raise HTTPException(409, "only your own photos that were not sent yet can be removed")
    return Response(status_code=204)
