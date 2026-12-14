"""Photos: processing (EXIF read then stripped, resized, bad files refused), the staged -> attached rule,
the photo routes, and photos in the visit report and PDF. No database or GCP: image_files is a dict here and
storage is the local backend in a temp dir."""
import io
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import config, images, photos, report
from app.access import PetAccess
from app.main import app
from app.routers import observations, pets

GPS_IFD = 0x8825


def jpeg(w=3000, h=2000, when="2026:09:21 19:05:00", orientation=None, gps=True, fmt="JPEG") -> bytes:
    img = Image.new("RGB", (w, h), (200, 120, 80))
    exif = Image.Exif()
    if when:
        exif.get_ifd(images.EXIF_IFD)[images.EXIF_DATETIME_ORIGINAL] = when
    if orientation:
        exif[0x0112] = orientation
    if gps:
        exif.get_ifd(GPS_IFD)[1] = "N"                                  # GPSLatitudeRef: a location is in there
    buf = io.BytesIO()
    img.save(buf, fmt, exif=exif) if fmt == "JPEG" else img.save(buf, fmt)
    return buf.getvalue()


# ---------------- app/images.py ----------------
def test_capture_time_is_read_then_all_exif_is_stripped():
    p = images.process(jpeg())
    assert p.captured_at == datetime(2026, 9, 21, 19, 5, tzinfo=config.TZ)
    out = Image.open(io.BytesIO(p.full))
    assert out.format == "JPEG" and not out.getexif() and not out.getexif().get_ifd(GPS_IFD)
    assert not Image.open(io.BytesIO(p.thumb)).getexif()


def test_resized_to_the_long_edge_with_a_small_thumbnail():
    p = images.process(jpeg(4000, 3000))
    assert (p.width, p.height) == (2048, 1536)
    assert max(Image.open(io.BytesIO(p.thumb)).size) == images.THUMB_EDGE


def test_rotated_phone_photo_is_stored_upright():
    p = images.process(jpeg(300, 200, orientation=6))                 # "rotate 90 CW to view"
    assert (p.width, p.height) == (200, 300)


def test_png_with_transparency_and_no_exif():
    img = Image.new("RGBA", (50, 40), (0, 0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    p = images.process(buf.getvalue())
    assert p.captured_at is None and Image.open(io.BytesIO(p.full)).getpixel((0, 0)) == (255, 255, 255)


def test_profile_photo_is_a_square():
    p = images.process_profile(jpeg(900, 600))
    assert (p.width, p.height) == (images.PROFILE_EDGE, images.PROFILE_EDGE)
    assert Image.open(io.BytesIO(p.thumb)).size == (images.PROFILE_THUMB, images.PROFILE_THUMB)


@pytest.mark.parametrize("data,status", [(b"", 422), (b"not an image at all", 415),
                                         (b"\xff" * (images.MAX_BYTES + 1), 413)])
def test_bad_uploads_are_refused(data, status):
    with pytest.raises(images.PhotoError) as e:
        images.process(data)
    assert e.value.status == status


def test_gif_is_refused():
    with pytest.raises(images.PhotoError) as e:
        images.process(jpeg(20, 20, fmt="GIF"))
    assert e.value.status == 415


def test_malformed_exif_date_is_ignored():
    assert images.process(jpeg(40, 30, when="yesterday-ish")).captured_at is None


# ---------------- a dict standing in for image_files ----------------
class FakeImages:
    """Just enough SQL for app/photos.py and the photo routes, keyed on what each statement does."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.pet_photo = {}

    def q(self, sql, params=(), one=False):
        s = " ".join(sql.split())
        out = None
        if s.startswith("INSERT INTO image_files"):
            iid, pet, user, mid, kind, bucket, key, tkey, sha, w, h, size, cap, up = params
            self.rows[iid] = dict(image_id=iid, pet_id=pet, uploaded_by=user, message_id=mid, kind=kind, bucket=bucket,
                                  object_key=key, thumb_key=tkey, width=w, height=h, captured_at=cap, uploaded_at=up)
            out = [self.rows[iid]]
        elif s.startswith("UPDATE image_files SET message_id"):
            mid, ids, pet, user = params
            out = []
            for i in ids:
                r = self.rows.get(i)
                if r and r["pet_id"] == pet and r["uploaded_by"] == user and r["message_id"] is None \
                        and r["kind"] == "observation":
                    r["message_id"] = mid
                    out.append({"image_id": i})
        elif s.startswith("SELECT count(*) AS n FROM image_files"):
            ids, pet, user = params
            out = [{"n": sum(1 for i in ids if (r := self.rows.get(i)) and r["pet_id"] == pet and r["uploaded_by"] == user
                             and r["message_id"] is None and r["kind"] == "observation")}]
        elif s.startswith("SELECT bucket, object_key, thumb_key FROM image_files"):
            iid, pet = params
            r = self.rows.get(iid)
            out = [r] if r and r["pet_id"] == pet else []
        elif s.startswith("DELETE FROM image_files"):
            iid, pet, user = params
            r = self.rows.get(iid)
            out = []
            if r and r["pet_id"] == pet and r["uploaded_by"] == user and r["message_id"] is None:
                del self.rows[iid]
                out = [{"image_id": iid}]
        elif s.startswith("SELECT image_id, message_id, bucket"):
            (mids,) = params
            out = sorted((r for r in self.rows.values() if r["message_id"] in mids), key=lambda r: r["uploaded_at"])
        elif s.startswith("UPDATE pets SET photo_id"):
            self.pet_photo[params[-1]] = params[0] if len(params) == 2 else None
            out = []
        else:
            out = []
        return (out[0] if out else None) if one else out


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(config, "LOCAL_STORAGE_DIR", str(tmp_path))
    f = FakeImages()
    for mod in (photos, observations, pets, report):
        monkeypatch.setattr(mod, "q", f.q)
    return f


@pytest.fixture
def client(db, caregivers):
    caregivers.as_user(app)
    c = TestClient(app)
    c.caregivers = caregivers
    return c


DAN = {"user_id": "u_dan", "display_name": "Dan", "zip_code": "02115", "interests": []}


def _upload(client, pet="p_mimi", data=None):
    return client.post(f"/api/pets/{pet}/photos", files={"file": ("cat.jpg", data or jpeg(800, 600), "image/jpeg")})


# ---------------- staged -> attached ----------------
def test_upload_stores_a_staged_photo_and_serves_it(client, db, tmp_path):
    r = _upload(client)
    assert r.status_code == 201
    iid = r.json()["image_id"]
    assert db.rows[iid]["message_id"] is None and r.json()["captured_at"].startswith("2026-09-21T19:05")
    full = client.get(f"/api/pets/p_mimi/photos/{iid}")
    thumb = client.get(f"/api/pets/p_mimi/photos/{iid}?size=thumb")
    assert full.headers["content-type"] == "image/jpeg" and "max-age" in full.headers["cache-control"]
    assert len(thumb.content) < len(full.content)
    assert list(tmp_path.rglob(f"photos/pets/p_mimi/*/*/{iid}.jpg"))          # the documented key layout


def test_not_an_image_is_415(client):
    assert _upload(client, data=b"hello").status_code == 415


def test_viewer_cannot_upload_and_strangers_get_404(client):
    client.caregivers.roles[("p_mimi", "u_dan")] = "viewer"
    client.caregivers.as_user(app, DAN)
    assert _upload(client).status_code == 403
    client.caregivers.roles.pop(("p_mimi", "u_dan"))
    assert _upload(client).status_code == 404


def test_text_note_attaches_its_photos(client, db, monkeypatch):
    monkeypatch.setattr(observations, "save_message", lambda *a, **k: None)
    monkeypatch.setattr(observations, "_hold_for_wrong_pet", lambda *a: None)
    monkeypatch.setattr(observations, "run_agent", lambda mid, *a, **k: {"message_id": mid, "status": "done", "items": []})
    ids = [_upload(client).json()["image_id"] for _ in range(2)]
    r = client.post("/api/pets/p_mimi/observations/text", json={"text": "Vomit on the rug.", "photo_ids": ids})
    assert r.status_code == 200 and r.json()["photos"] == ids
    assert {db.rows[i]["message_id"] for i in ids} == {r.json()["message_id"]}
    # sent photos are evidence now: they cannot be deleted, nor sent again with another note
    assert client.delete(f"/api/pets/p_mimi/photos/{ids[0]}").status_code == 409
    again = client.post("/api/pets/p_mimi/observations/text", json={"text": "again", "photo_ids": ids[:1]})
    assert again.status_code == 422


def test_pending_returns_only_photos_attached_to_each_note(db, monkeypatch):
    attached = photos.store("p_mimi", "u_rita", jpeg(800, 600))["image_id"]
    photos.store("p_mimi", "u_rita", jpeg(800, 600))  # Remains staged.
    photos.attach("m1", "p_mimi", "u_rita", [attached])
    monkeypatch.setattr(observations, "q", lambda *args: [
        {"message_id": "m1", "author_id": "u_rita"},
        {"message_id": "m2", "author_id": "u_rita"},
    ])

    rows = observations.list_pending(PetAccess("p_mimi", {"user_id": "u_rita"}, "owner"))

    assert [row["photos"] for row in rows] == [[attached], []]


def test_someone_elses_staged_photo_cannot_be_attached(client, db, monkeypatch):
    saved = []
    monkeypatch.setattr(observations, "save_message", lambda *a, **k: saved.append(a))
    iid = _upload(client).json()["image_id"]                           # Rita's
    client.caregivers.roles[("p_mimi", "u_dan")] = "editor"
    client.caregivers.as_user(app, DAN)
    r = client.post("/api/pets/p_mimi/observations/text", json={"text": "x", "photo_ids": [iid]})
    assert r.status_code == 422 and not saved                          # checked before the note is saved
    assert client.delete(f"/api/pets/p_mimi/photos/{iid}").status_code == 409


def test_too_many_photos_for_one_note(db):
    with pytest.raises(Exception) as e:
        photos.check_attachable("p_mimi", "u_rita", [f"img_{i}" for i in range(images.MAX_PER_MESSAGE + 1)])
    assert e.value.status_code == 422


def test_staged_photo_can_be_removed(client, db):
    iid = _upload(client).json()["image_id"]
    assert client.delete(f"/api/pets/p_mimi/photos/{iid}").status_code == 204 and iid not in db.rows


def test_photo_of_another_pet_is_404(client):
    iid = _upload(client).json()["image_id"]
    client.caregivers.roles[("p_pepper", "u_rita")] = "owner"
    assert client.get(f"/api/pets/p_pepper/photos/{iid}").status_code == 404


# ---------------- profile photo ----------------
def test_profile_photo_set_and_cleared(client, db):
    r = client.post("/api/pets/p_mimi/photo", files={"file": ("me.jpg", jpeg(900, 600), "image/jpeg")})
    pid = r.json()["photo_id"]
    assert r.status_code == 200 and db.pet_photo["p_mimi"] == pid and db.rows[pid]["kind"] == "profile"
    assert (db.rows[pid]["width"], db.rows[pid]["height"]) == (512, 512)
    assert client.delete("/api/pets/p_mimi/photo").status_code == 204 and db.pet_photo["p_mimi"] is None


def test_viewer_cannot_change_the_profile_photo(client):
    client.caregivers.roles[("p_mimi", "u_dan")] = "viewer"
    client.caregivers.as_user(app, DAN)
    assert client.post("/api/pets/p_mimi/photo", files={"file": ("me.jpg", jpeg(90, 60), "image/jpeg")}).status_code == 403


# ---------------- report ----------------
def _event(msgs):
    return {"event_id": "ev1", "event_type": "vomiting", "occurred_start": datetime(2026, 9, 21, 19, tzinfo=config.TZ),
            "occurred_end": None, "time_certainty": "exact", "time_text": None, "attributes": {"content": "food"},
            "uncertain_fields": [], "current_version": 1, "msgs": msgs, "reporters": ["Rita"], "voices": ["Rita"]}


def test_observation_line_counts_its_photos():
    d = {"events": [_event(["m01", "m02"])], "pending": [], "photos": {"m01": [{}], "m02": [{}, {}]}}
    md, _ = report.facts_markdown(d)
    assert "_(3 photos)_" in md
    d["photos"] = {}
    assert "photo" not in report.facts_markdown(d)[0]


def test_pdf_embeds_photos_under_their_note(db):
    p = photos.store("p_mimi", "u_rita", jpeg(800, 600))
    q_rows = db.q("SELECT image_id, message_id, bucket", (["m01"],))
    assert q_rows == []                                                 # staged photos are not evidence yet
    db.rows[p["image_id"]]["message_id"] = "m01"
    by_msg = photos.by_message(["m01"])
    msg = {"message_id": "m01", "submitted_at": datetime(2026, 9, 21, 20, tzinfo=config.TZ), "modality": "text",
           "transcript": "Threw up after dinner.", "author": "Rita", "relation": "owner"}
    with_photo = report.render_pdf("# Visit report", [msg], by_msg)
    without = report.render_pdf("# Visit report", [msg])
    assert b"/Subtype /Image" in with_photo and b"/Subtype /Image" not in without   # an embedded XObject


def test_pdf_survives_a_missing_photo(db):
    msg = {"message_id": "m01", "submitted_at": datetime(2026, 9, 21, 20, tzinfo=config.TZ), "modality": "text",
           "transcript": "x", "author": "Rita"}
    gone = {"m01": [{"image_id": "img_x", "bucket": "b", "thumb_key": "nope.jpg", "width": 4, "height": 3,
                     "captured_at": None, "uploaded_at": datetime(2026, 9, 21, tzinfo=config.TZ)}]}
    assert report.render_pdf("# r", [msg], gone).startswith(b"%PDF")


def test_build_returns_photo_ids_per_message(db, monkeypatch):
    monkeypatch.setattr(report, "collect", lambda *a: {
        "pet": {"name": "Mimi", "sex": None, "species": "cat", "conditions": []}, "events": [_event(["m01"])],
        "pending": [], "messages": [], "start": a[1], "end": a[2],
        "photos": {"m01": [{"image_id": "img_a"}]}})
    monkeypatch.setattr(report, "render_pdf", lambda *a: b"%PDF")
    monkeypatch.setattr(config, "REPORT_SUMMARY", "counts")
    r = report.build("p_mimi", date(2026, 9, 21), date(2026, 10, 1))
    assert r["photos"] == {"m01": ["img_a"]} and "_(1 photo)_" in r["markdown"]
