"""Storing photos and linking them to notes. Shared by the record routes, the pet profile route and the seed,
so a seeded photo takes exactly the path a real upload does (app/images.py does the pixel work)."""
import uuid
from datetime import datetime

from fastapi import HTTPException

from . import config, images, storage
from .db import q

PHOTO_COLS = "image_id, message_id, kind, width, height, captured_at, uploaded_at"


def store(pet_id: str, user_id: str, data: bytes, kind: str = "observation", image_id: str | None = None,
          message_id: str | None = None, uploaded_at: datetime | None = None) -> dict:
    """Process, write the full image and its thumbnail, and record them. Returns the image_files row.
    `uploaded_at` is for the seed, which replays notes sent in the past; a real upload happens now."""
    try:
        p = images.process_profile(data) if kind == "profile" else images.process(data)
    except images.PhotoError as e:
        raise HTTPException(e.status, e.detail)
    iid = image_id or "img_" + uuid.uuid4().hex[:10]
    now = uploaded_at or datetime.now(config.TZ)
    bucket = config.GCS_BUCKET_FILES
    key, tkey = storage.photo_key(pet_id, iid, now), storage.photo_key(pet_id, iid, now, thumb=True)
    meta = {"pet_id": pet_id, "image_id": iid}
    sha = storage.put_bytes(bucket, key, p.full, "image/jpeg", meta)
    storage.put_bytes(bucket, tkey, p.thumb, "image/jpeg", meta)
    return q(f"""INSERT INTO image_files(image_id, pet_id, uploaded_by, message_id, kind, bucket, object_key, thumb_key,
                                        sha256, width, height, size_bytes, captured_at, uploaded_at)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {PHOTO_COLS}""",
             (iid, pet_id, user_id, message_id, kind, bucket, key, tkey, sha, p.width, p.height, len(p.full),
              p.captured_at, now), one=True)


def attach(message_id: str, pet_id: str, user_id: str, ids: list[str] | None) -> list[str]:
    """Link staged photos to the note sent with them. Only the caller's own staged photos of this pet qualify;
    anything else (someone else's photo, another pet's, one already sent) refuses the whole set."""
    ids = list(dict.fromkeys(i for i in (ids or []) if i))
    if not ids:
        return []
    if len(ids) > images.MAX_PER_MESSAGE:
        raise HTTPException(422, f"at most {images.MAX_PER_MESSAGE} photos per note")
    rows = q("""UPDATE image_files SET message_id=%s
                WHERE image_id = ANY(%s) AND pet_id=%s AND uploaded_by=%s AND message_id IS NULL AND kind='observation'
                RETURNING image_id""", (message_id, ids, pet_id, user_id))
    if len(rows) != len(ids):
        raise HTTPException(422, "a photo is not yours to attach, belongs to another pet, or was already sent")
    return ids


def check_attachable(pet_id: str, user_id: str, ids: list[str] | None) -> list[str]:
    """The same rule as attach(), checked before the note is saved, so a bad photo id never leaves a note
    behind without its photos."""
    ids = list(dict.fromkeys(i for i in (ids or []) if i))
    if not ids:
        return []
    if len(ids) > images.MAX_PER_MESSAGE:
        raise HTTPException(422, f"at most {images.MAX_PER_MESSAGE} photos per note")
    n = q("""SELECT count(*) AS n FROM image_files WHERE image_id = ANY(%s) AND pet_id=%s AND uploaded_by=%s
             AND message_id IS NULL AND kind='observation'""", (ids, pet_id, user_id), one=True)["n"]
    if n != len(ids):
        raise HTTPException(422, "a photo is not yours to attach, belongs to another pet, or was already sent")
    return ids


def by_message(message_ids: list[str]) -> dict[str, list[dict]]:
    """Photo rows grouped by message, oldest first; includes the storage keys (for the PDF)."""
    if not message_ids:
        return {}
    out: dict[str, list[dict]] = {}
    for r in q("""SELECT image_id, message_id, bucket, object_key, thumb_key, width, height, captured_at, uploaded_at
                  FROM image_files WHERE message_id = ANY(%s) ORDER BY uploaded_at, image_id""", (list(message_ids),)):
        out.setdefault(r["message_id"], []).append(r)
    return out
