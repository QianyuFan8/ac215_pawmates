"""Record & Confirm endpoints. Every route is scoped to one pet: /api/pets/{pet_id}/...
Read routes need viewer access, recording needs editor, see app/access.py."""
import logging
import time
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from .. import config, obs, storage, stt
from ..access import PetAccess, can_resolve, pet_role
from ..agent import pipeline
from ..agent.pg_store import PgStore
from ..db import q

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


def run_agent(message_id, pet_id, transcript, submitted_at, reply_to, modality="text", user_id=None):
    t0 = time.time()
    res = pipeline.process_message(store, {"message_id": message_id, "pet_id": pet_id, "transcript": transcript,
                                           "submitted_at": submitted_at, "reply_to": reply_to, "user_id": user_id})
    q("UPDATE messages SET status=%s WHERE message_id=%s", (res["status"], message_id))
    x = res.pop("extraction", None) or {}
    extractor = "rules_fallback" if x.get("_fallback_reason") else "llm" if "_meta" in x else "rules"
    obs.event("observation", modality=modality, status=res["status"], extractor=extractor, reply=bool(reply_to),
              items=len(res.get("items", [])), latency_ms=int((time.time() - t0) * 1000))
    for it in res.get("items", []):   # one line per decision: the agent_decisions metric counts them by type
        obs.event("agent_decision", decision=it.get("decision"), extractor=extractor)
    return res


def _check_reply_to(pet_id: str, reply_to: str | None):
    """A clarification answer must answer a note about the same pet."""
    if reply_to and not q("SELECT 1 FROM messages WHERE message_id=%s AND pet_id=%s", (reply_to, pet_id), one=True):
        raise HTTPException(404, "reply_to message not found for this pet")


@router.post("/observations/audio")
async def post_audio(file: UploadFile = File(...), reply_to: str | None = Form(None), acc: PetAccess = editor):
    _check_reply_to(acc.pet_id, reply_to)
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
        asr = stt.transcribe(data, uri)                                                                   # 2. Google Speech-to-Text v2
    except Exception as e:
        obs.event("stt", logging.ERROR, outcome="error", error=type(e).__name__, bytes=len(data))
        raise HTTPException(502, f"Speech-to-Text failed ({type(e).__name__}). Type the note instead.")
    obs.event("stt", outcome="ok", latency_ms=int((time.time() - t0) * 1000), bytes=len(data),
              confidence=asr.get("confidence"), low_confidence_words=len(asr.get("low_confidence_words", [])))
    save_message(mid, acc.pet_id, now, "audio", asr["text"], aid, reply_to, asr.get("model"), asr.get("confidence"),
                 user_id=acc.user_id)
    return {"transcript": asr["text"], "low_confidence_words": asr.get("low_confidence_words", []),
            **run_agent(mid, acc.pet_id, asr["text"], now, reply_to, modality="audio", user_id=acc.user_id)}


class TextIn(BaseModel):
    text: str
    reply_to: str | None = None


@router.post("/observations/text")
def post_text(body: TextIn, acc: PetAccess = editor):
    _check_reply_to(acc.pet_id, body.reply_to)
    mid = "msg_" + uuid.uuid4().hex[:8]
    now = datetime.now(config.TZ)
    save_message(mid, acc.pet_id, now, "text", body.text, reply_to=body.reply_to, user_id=acc.user_id)
    return {"transcript": body.text, **run_agent(mid, acc.pet_id, body.text, now, body.reply_to, user_id=acc.user_id)}


class Resolve(BaseModel):
    choice: str  # confirm | discard | keep_existing | use_new | mark_uncertain


LEAVES_EVENT_AS_IS = {"discard", "keep_existing"}


@router.post("/pending/{pending_id}")
def resolve(pending_id: int, body: Resolve, acc: PetAccess = editor):
    p = store.get_pending(pending_id)
    if not p or p["state"] != "open" or p.get("pet_id") != acc.pet_id:
        raise HTTPException(404, "no open pending action")
    m = q("SELECT message_id, pet_id, user_id FROM messages WHERE message_id=%s", (p["message_id"],), one=True)
    if not can_resolve(acc, p, m["user_id"]):
        raise HTTPException(403, "this item is waiting for another caregiver")
    if p.get("target_event_id") and p.get("target_version") and body.choice not in LEAVES_EVENT_AS_IS:
        # another caregiver changed the event after this proposal was made: applying it would overwrite their
        # change with a diff computed against the old version. Discarding (or keeping the event) is always allowed.
        cur = q("SELECT current_version FROM events WHERE event_id=%s", (p["target_event_id"],), one=True)
        if cur and cur["current_version"] != p["target_version"]:
            raise HTTPException(409, f"Someone updated this event since (now v{cur['current_version']}, this proposal "
                                     f"was made against v{p['target_version']}). Discard it and record the note again.")
    res = pipeline.resolve_pending(store, pending_id, body.choice,
                                   {"message_id": m["message_id"], "pet_id": m["pet_id"], "user_id": acc.user_id})
    q("UPDATE pending_actions SET resolved_by=%s WHERE pending_id=%s", (acc.user_id, pending_id))
    return res


@router.get("/pending")
def list_pending(acc: PetAccess = viewer):
    rows = q("""SELECT p.pending_id, p.message_id, p.kind, p.decision, p.question, p.options, p.candidate,
                       p.assignees, p.target_event_id, p.target_version, m.transcript, m.user_id AS author_id,
                       u.display_name AS author
                FROM pending_actions p JOIN messages m USING (message_id) JOIN users u ON u.user_id = m.user_id
                WHERE p.pet_id=%s AND p.state='open' ORDER BY p.pending_id""", (acc.pet_id,))
    for r in rows:
        r["can_resolve"] = can_resolve(acc, r, r["author_id"])
    return rows


@router.get("/timeline")
def timeline(limit: int = 50, offset: int = 0, acc: PetAccess = viewer):
    return q("""SELECT e.event_id, e.event_type, e.occurred_start, e.occurred_end, e.time_certainty, e.time_text,
                       e.attributes, e.uncertain_fields, e.current_version,
                       json_agg(json_build_object('message_id', ev.message_id, 'relation', ev.relation,
                                                  'user_id', m.user_id, 'author', u.display_name)
                                ORDER BY m.submitted_at) AS evidence
                FROM events e JOIN event_evidence ev USING (event_id)
                     JOIN messages m ON m.message_id = ev.message_id JOIN users u ON u.user_id = m.user_id
                WHERE e.pet_id=%s AND e.status='confirmed'
                GROUP BY e.event_id ORDER BY e.occurred_start DESC LIMIT %s OFFSET %s""",
             (acc.pet_id, limit, offset))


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
                       m.user_id, u.display_name AS author
                FROM messages m LEFT JOIN audio_files a USING (audio_id) JOIN users u ON u.user_id = m.user_id
                WHERE m.pet_id=%s ORDER BY m.submitted_at DESC LIMIT %s""", (acc.pet_id, limit))


@router.get("/messages/{message_id}")
def message(message_id: str, acc: PetAccess = viewer):
    """One message for the evidence view: who said what, when, and whether there is audio to play."""
    r = q("""SELECT m.message_id, m.submitted_at, m.modality, m.transcript, m.status, m.reply_to,
                    m.audio_id IS NOT NULL AS has_audio, m.user_id, u.display_name AS author, c.relation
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
