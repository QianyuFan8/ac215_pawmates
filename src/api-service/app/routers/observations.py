"""Record & Confirm endpoints."""
import logging
import time
import uuid
from datetime import datetime

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from .. import config, obs, storage, stt
from ..agent import pipeline
from ..agent.pg_store import PgStore
from ..db import q

router = APIRouter(prefix="/api", tags=["record"])
store = PgStore()


def save_message(message_id, pet_id, submitted_at, modality, transcript, audio_id=None, reply_to=None,
                 asr_model=None, asr_conf=None, user_id=None):
    q("""INSERT INTO messages(message_id, pet_id, user_id, submitted_at, modality, audio_id, transcript, asr_model,
         asr_confidence, reply_to, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'transcribed')""",
      (message_id, pet_id, user_id or config.DEMO_USER_ID, submitted_at, modality, audio_id, transcript, asr_model, asr_conf,
       reply_to))


def store_audio(message_id, pet_id, submitted_at, data: bytes, duration=None, sr=None, content_type="audio/wav") -> str:
    ext = {"audio/wav": "wav", "audio/x-wav": "wav", "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"}.get(
        content_type.split(";")[0], "bin")
    key = storage.audio_key(pet_id, message_id, submitted_at, ext)
    sha = storage.put_bytes(config.GCS_BUCKET_AUDIO, key, data, content_type, {"pet_id": pet_id, "message_id": message_id})
    aid = "au_" + message_id
    q("""INSERT INTO audio_files(audio_id, bucket, object_key, content_type, sha256, duration_s, sample_rate, size_bytes)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (aid, config.GCS_BUCKET_AUDIO, key, content_type.split(";")[0], sha, duration, sr, len(data)))
    return aid, storage.uri(config.GCS_BUCKET_AUDIO, key)


def run_agent(message_id, pet_id, transcript, submitted_at, reply_to, modality="text"):
    t0 = time.time()
    res = pipeline.process_message(store, {"message_id": message_id, "pet_id": pet_id, "transcript": transcript,
                                           "submitted_at": submitted_at, "reply_to": reply_to})
    q("UPDATE messages SET status=%s WHERE message_id=%s", (res["status"], message_id))
    x = res.pop("extraction", None) or {}
    extractor = "rules_fallback" if x.get("_fallback_reason") else "llm" if "_meta" in x else "rules"
    obs.event("observation", modality=modality, status=res["status"], extractor=extractor, reply=bool(reply_to),
              items=len(res.get("items", [])), latency_ms=int((time.time() - t0) * 1000))
    for it in res.get("items", []):   # one line per decision: the agent_decisions metric counts them by type
        obs.event("agent_decision", decision=it.get("decision"), extractor=extractor)
    return res


@router.post("/observations/audio")
async def post_audio(file: UploadFile = File(...), reply_to: str | None = Form(None)):
    data = await file.read()
    mid = "msg_" + uuid.uuid4().hex[:8]
    now = datetime.now(config.TZ)
    if config.STT_BACKEND == "none":
        # the default in .env.example: the feature exists but this deployment has no speech backend
        raise HTTPException(503, "Voice notes are turned off in this deployment (STT_BACKEND=none). "
                                 "Type the note instead.")
    aid, uri = store_audio(mid, config.DEMO_PET_ID, now, data, content_type=file.content_type or "audio/wav")  # 1. raw audio -> Cloud Storage
    t0 = time.time()
    try:
        asr = stt.transcribe(data, uri)                                                                      # 2. Google Speech-to-Text v2
    except Exception as e:
        obs.event("stt", logging.ERROR, outcome="error", error=type(e).__name__, bytes=len(data))
        raise HTTPException(502, f"Speech-to-Text failed ({type(e).__name__}). Type the note instead.")
    obs.event("stt", outcome="ok", latency_ms=int((time.time() - t0) * 1000), bytes=len(data),
              confidence=asr.get("confidence"), low_confidence_words=len(asr.get("low_confidence_words", [])))
    save_message(mid, config.DEMO_PET_ID, now, "audio", asr["text"], aid, reply_to, asr.get("model"), asr.get("confidence"))
    return {"transcript": asr["text"], "low_confidence_words": asr.get("low_confidence_words", []),
            **run_agent(mid, config.DEMO_PET_ID, asr["text"], now, reply_to, modality="audio")}


class TextIn(BaseModel):
    text: str
    reply_to: str | None = None


@router.post("/observations/text")
def post_text(body: TextIn):
    mid = "msg_" + uuid.uuid4().hex[:8]
    now = datetime.now(config.TZ)
    save_message(mid, config.DEMO_PET_ID, now, "text", body.text, reply_to=body.reply_to)
    return {"transcript": body.text, **run_agent(mid, config.DEMO_PET_ID, body.text, now, body.reply_to)}


class Resolve(BaseModel):
    choice: str  # confirm | discard | keep_existing | use_new | mark_uncertain


@router.post("/pending/{pending_id}")
def resolve(pending_id: int, body: Resolve):
    p = store.get_pending(pending_id)
    if not p or p["state"] != "open":
        raise HTTPException(404, "no open pending action")
    m = q("SELECT * FROM messages WHERE message_id=%s", (p["message_id"],), one=True)
    return pipeline.resolve_pending(store, pending_id, body.choice, {"message_id": m["message_id"], "pet_id": m["pet_id"]})


@router.get("/pending")
def list_pending():
    return q("""SELECT p.pending_id, p.message_id, p.kind, p.decision, p.question, p.options, p.candidate, m.transcript
                FROM pending_actions p JOIN messages m USING (message_id) WHERE p.state='open' ORDER BY p.pending_id""")


@router.get("/timeline")
def timeline(limit: int = 50, offset: int = 0):
    return q("""SELECT e.event_id, e.event_type, e.occurred_start, e.occurred_end, e.time_certainty, e.time_text,
                       e.attributes, e.uncertain_fields, e.current_version,
                       json_agg(json_build_object('message_id', ev.message_id, 'relation', ev.relation)) AS evidence
                FROM events e JOIN event_evidence ev USING (event_id)
                WHERE e.pet_id=%s AND e.status='confirmed'
                GROUP BY e.event_id ORDER BY e.occurred_start DESC LIMIT %s OFFSET %s""",
             (config.DEMO_PET_ID, limit, offset))


@router.get("/events/{event_id}/versions")
def versions(event_id: str):
    return q("SELECT * FROM event_versions WHERE event_id=%s ORDER BY version", (event_id,))


@router.get("/messages")
def messages(limit: int = 50):
    return q("""SELECT m.message_id, m.submitted_at, m.modality, m.transcript, m.status, m.reply_to, a.object_key
                FROM messages m LEFT JOIN audio_files a USING (audio_id) WHERE m.pet_id=%s
                ORDER BY m.submitted_at DESC LIMIT %s""", (config.DEMO_PET_ID, limit))


@router.get("/messages/{message_id}")
def message(message_id: str):
    """One message for the evidence view: what the caregiver said, when, and whether there is audio to play."""
    r = q("""SELECT message_id, submitted_at, modality, transcript, status, reply_to, audio_id IS NOT NULL AS has_audio
             FROM messages WHERE message_id=%s AND pet_id=%s""", (message_id, config.DEMO_PET_ID), one=True)
    if not r:
        raise HTTPException(404, "message not found")
    if r["reply_to"]:
        prev = q("SELECT transcript FROM messages WHERE message_id=%s", (r["reply_to"],), one=True)
        r["reply_to_transcript"] = prev["transcript"] if prev else None
    return r


@router.get("/messages/{message_id}/audio")
def message_audio(message_id: str):
    """Streams the raw note from Cloud Storage through the API (buckets stay private, no signed URLs needed)."""
    r = q("""SELECT a.bucket, a.object_key, a.content_type FROM messages m JOIN audio_files a USING (audio_id)
             WHERE m.message_id=%s""", (message_id,), one=True)
    if not r:
        raise HTTPException(404)
    return Response(storage.get_bytes(r["bucket"], r["object_key"]), media_type=r["content_type"])
