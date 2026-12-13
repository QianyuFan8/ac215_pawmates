"""Pipeline step 4 - case-ingest: schema (if missing) -> the case's people and pet -> each note of the case is
stored (raw audio -> Cloud Storage / local volume), transcribed (gold or Speech-to-Text), run through the
Record & Reconcile agent into Postgres as its author -> visit report PDF for the case window.

Several cases can be loaded in one run (SEED_CASE=case01+case11): cases that share a user_id are one household,
e.g. Rita owns Mimi (case01) and Pepper (case11). A case's `caregivers` (pet_profile.json) become users with their
role on that pet; each note is recorded as its `user_id`, and a gold conflict is settled by its `resolved_by`.

    local:      part of `docker compose up` (service case-ingest)
    Cloud Run:  gcloud run jobs execute betterpaws-seed --wait   (created by src/deployment/deploy_cloudrun.sh seed)
Outputs ($ARTIFACTS_DIR): case/case_ingest.json (snapshot id, per-message decisions, per case), case/visit_report.pdf/.md
(the first case), case/<case>/visit_report.pdf/.md (every case), logs/case-ingest.log
Env:
    SEED_CASE=case01+case11+case12+case13    case folder(s) under $DATA_DIR/observations, separated by + or , (text-only cases have
                                             no audio: messages are typed notes)
    SEED_USE_ASR=0|1           1 = transcribe the WAVs with Google Speech-to-Text instead of using gold transcripts
    SEED_RESOLVE=gold|open     gold = auto-confirm + apply the gold conflict resolution; open = leave pending for the UI
    SEED_RESET=0|1             1 = first delete this case's pet records (messages, events, pending, reports, audio rows)
                               and replay it, e.g. after an agent fix; the user, the pet, groups and chat history stay
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

import hashlib
import logging
import re
import sys
from datetime import date

from .. import config, photos, report, schema, storage, stt
from ..agent import pipeline
from ..agent.pg_store import PgStore
from ..db import J, pool, q
from ..routers.observations import save_message, store_audio

CASES = [Path(config.DATA_DIR) / "observations" / c for c in re.split(r"[+,\s]+", os.getenv("SEED_CASE", "case01+case11+case12+case13")) if c]
USE_ASR = os.getenv("SEED_USE_ASR", "0") == "1"
RESOLVE = os.getenv("SEED_RESOLVE", "gold")
RESET = os.getenv("SEED_RESET", "0") == "1"
ARTIFACTS = Path(os.getenv("ARTIFACTS_DIR", "/artifacts"))


def _logger():
    (ARTIFACTS / "logs").mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("case-ingest")
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [case-ingest] %(levelname)s %(message)s", "%Y-%m-%dT%H:%M:%S")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(ARTIFACTS / "logs" / "case-ingest.log")):
        h.setFormatter(fmt); log.addHandler(h)
    return log


log = _logger()


def snapshot_id(directory: Path, prefix: str) -> dict:
    """Same algorithm as rag/kb.py: sha256 over (relative path, file sha256) of all files."""
    files = sorted(p for p in directory.rglob("*")
                   if p.is_file() and not any(part.startswith(".") for part in p.relative_to(directory).parts))
    h = hashlib.sha256()
    for p in files:
        h.update(str(p.relative_to(directory)).encode()); h.update(hashlib.sha256(p.read_bytes()).digest())
    return {"snapshot_id": f"{prefix}-{h.hexdigest()[:12]}", "files": len(files)}


def apply_schema():
    """Bring the schema up to date before loading a case. Which files run, and the record of what has
    already been applied, live in app/schema.py - the same code `python -m app.scripts.migrate` uses, so a
    local `docker compose up` and a production migration cannot drift apart."""
    with pool().connection() as conn:
        for name in schema.apply_pending(conn):
            log.info("applied schema %s", name)


def reset_pet(pet_id: str):
    """Delete one pet's observation records, children before parents, in one transaction."""
    msgs = "SELECT message_id FROM messages WHERE pet_id=%s"
    evs = "SELECT event_id FROM events WHERE pet_id=%s"
    with pool().connection() as conn:
        audio = [r["audio_id"] for r in conn.execute("SELECT audio_id FROM messages WHERE pet_id=%s AND audio_id IS NOT NULL",
                                            (pet_id,)).fetchall()]
        for sql, n in [
            (f"DELETE FROM pending_actions WHERE message_id IN ({msgs}) OR target_event_id IN ({evs})", 2),
            (f"DELETE FROM event_evidence WHERE event_id IN ({evs}) OR message_id IN ({msgs})", 2),
            (f"DELETE FROM event_versions WHERE event_id IN ({evs}) OR source_message_id IN ({msgs})", 2),
            ("DELETE FROM events WHERE pet_id=%s", 1),
            ("UPDATE messages SET reply_to=NULL WHERE pet_id=%s", 1),
            ("UPDATE pets SET photo_id=NULL WHERE pet_id=%s", 1),
            (f"DELETE FROM image_files WHERE pet_id=%s OR message_id IN ({msgs})", 2),
            ("DELETE FROM messages WHERE pet_id=%s", 1),
            ("DELETE FROM reports WHERE pet_id=%s", 1),
            ("DELETE FROM baseline_measurements WHERE pet_id=%s", 1),
        ]:
            conn.execute(sql, (pet_id,) * n)
        if audio:
            conn.execute("DELETE FROM audio_files WHERE audio_id = ANY(%s)", (audio,))
    log.info("reset: deleted the observation records of %s (%d audio rows)", pet_id, len(audio))


def db_id(case: Path, message_id: str | None) -> str | None:
    """Case message ids (m01, m02, ...) repeat across cases; in the database they are one namespace. "m01-case11"
    still starts with m, so report citations [m01-case11] keep linking to the note."""
    return f"{message_id}-{case.name}" if message_id else None


def case_photos(case: Path) -> dict:
    """photos_manifest.jsonl (written by tools/generate_photos.py) by message id; None = the profile photo.
    Only photos whose file is there: a case without generated photos seeds exactly as before."""
    path = case / "photos_manifest.jsonl"
    out: dict = {}
    for r in map(json.loads, path.read_text().splitlines() if path.exists() else []):
        if (case / r["file"]).exists():
            out.setdefault(r.get("message_id"), []).append(r)
    return out


def seed_photo(case: Path, row: dict, pet_id: str, user_id: str, at: datetime, message_id: str | None = None) -> str:
    """Through photos.store, the path a real upload takes (EXIF capture time read, then stripped)."""
    kind = "observation" if message_id else "profile"
    r = photos.store(pet_id, user_id, (case / row["file"]).read_bytes(), kind=kind,
                     image_id=f"img_{row['photo_id']}-{case.name}", message_id=message_id, uploaded_at=at)
    return r["image_id"]


def caregivers(prof: dict) -> list[dict]:
    """`caregivers` in pet_profile.json, or just the owner (`user`) for single-caregiver cases."""
    return prof.get("caregivers") or [{**prof["user"], "role": "owner", "relation": "owner"}]


def seed_case(case: Path) -> dict:
    t0 = time.time()
    snap = snapshot_id(case, "case")
    log.info("case=%s snapshot=%s files=%d storage=%s stt=%s", case.name, snap["snapshot_id"], snap["files"],
             config.STORAGE_BACKEND, "google" if USE_ASR else "gold transcripts")
    prof = json.load(open(case / "pet_profile.json"))
    owner, p = prof["user"], prof["pet"]
    carers = caregivers(prof)
    names = {c["user_id"]: c["display_name"] for c in carers}
    decisions = []
    if RESET:
        reset_pet(p["pet_id"])
    if q("SELECT 1 FROM messages WHERE pet_id=%s LIMIT 1", (p["pet_id"],)):
        log.info("%s already in the database - skipping replay (docker compose down -v to start clean)", case.name)
    else:
        for c in carers:
            q("""INSERT INTO users(user_id, display_name, zip_code, interests, is_demo) VALUES (%s,%s,%s,%s,TRUE)
                 ON CONFLICT DO NOTHING""", (c["user_id"], c["display_name"], c.get("zip_code"),
                                             ["ckd", "senior"] if c["role"] == "owner" else []))
        q("""INSERT INTO pets(pet_id, owner_id, name, species, breed, sex, birth_date, conditions, care_plan)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
          (p["pet_id"], owner["user_id"], p["name"], p["species"], p["breed"], p["sex"], p["birth_date"],
           J(p["conditions"]), J(p["care_plan_from_vet"])))
        for c in carers:
            q("""INSERT INTO pet_caregivers(pet_id, user_id, role, relation, invited_by, valid_until)
                 VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
              (p["pet_id"], c["user_id"], c["role"], c.get("relation"),
               None if c["role"] == "owner" else owner["user_id"], c.get("valid_until")))
        pics = case_photos(case)
        for row in pics.get(None, [])[:1]:     # the profile photo, uploaded by the owner before the first note
            first = min(datetime.fromisoformat(json.loads(x)["submitted_at"]) for x in open(case / "messages.jsonl"))
            pid = seed_photo(case, row, p["pet_id"], owner["user_id"], first)
            q("UPDATE pets SET photo_id=%s WHERE pet_id=%s", (pid, p["pet_id"]))
        for b in p["baseline_measurements"]:
            q("INSERT INTO baseline_measurements(pet_id, m_type, value, unit, measured_on, source) VALUES (%s,%s,%s,%s,%s,%s)",
              (p["pet_id"], b["type"], b["value"], b["unit"], b["measured_on"], b["source"]))

        mpath = case / "audio_manifest.jsonl"
        manifest = {r["message_id"]: r for r in map(json.loads, open(mpath))} if mpath.exists() else {}
        gold_res = {c["message_id"]: c for c in map(json.loads, open(case / "clarifications_gold.jsonl"))
                    if c.get("gold_resolution")}
        store = PgStore()
        for line in open(case / "messages.jsonl"):
            m = json.loads(line)
            gold_mid = m["message_id"]
            m = {**m, "message_id": db_id(case, gold_mid), "reply_to": db_id(case, m["reply_to"])}
            author = m.get("user_id") or owner["user_id"]
            ts = datetime.fromisoformat(m["submitted_at"])
            text, model, conf, aid = m["transcript"], "gold", None, None
            has_audio = m.get("modality") == "audio" and m.get("audio_file") and (case / m["audio_file"]).exists()
            if has_audio:
                audio = (case / m["audio_file"]).read_bytes()
                mf = manifest.get(m["message_id"], {})
                aid, uri = store_audio(m["message_id"], p["pet_id"], ts, audio, mf.get("duration_s"), mf.get("sample_rate"))
                if USE_ASR:
                    a = stt.transcribe(audio, uri, phrases=config.STT_PHRASES + [p["name"]])
                    text, model, conf = a["text"], a["model"], a.get("confidence")
            save_message(m["message_id"], p["pet_id"], ts, "audio" if has_audio else "text", text, aid, m["reply_to"],
                         model if has_audio else None, conf, user_id=author)
            for row in pics.get(gold_mid, []):                    # photos sent with this note
                seed_photo(case, row, p["pet_id"], author, ts, m["message_id"])
            res = pipeline.process_message(store, {"message_id": m["message_id"], "pet_id": p["pet_id"], "transcript": text,
                                                   "submitted_at": ts, "reply_to": m["reply_to"],
                                                   "user_id": author, "author_name": names.get(author)},
                                           auto_confirm=(RESOLVE == "gold"))
            for it in res.get("items", []):
                g = gold_res.get(gold_mid)
                if it.get("decision") == "conflict" and RESOLVE == "gold" and g:
                    who = g.get("resolved_by") or owner["user_id"]
                    pipeline.resolve_pending(store, it["pending_id"], g["gold_resolution"],
                                             {"message_id": m["message_id"], "pet_id": p["pet_id"], "user_id": who})
                    q("UPDATE pending_actions SET resolved_by=%s WHERE pending_id=%s", (who, it["pending_id"]))
                    res["status"] = "done"
            q("UPDATE messages SET status=%s WHERE message_id=%s", (res["status"], m["message_id"]))
            dec = [i.get("decision") for i in res.get("items", [])] or ["query"]
            decisions.append({"message_id": m["message_id"], "user_id": author, "audio": storage.uri(
                config.GCS_BUCKET_AUDIO, storage.audio_key(p["pet_id"], m["message_id"], ts)) if has_audio else None,
                "status": res["status"], "decisions": dec, "answer": res.get("answer", {}).get("text")})
            log.info("%s %-8s %-20s %s", m["message_id"], author, res["status"], dec)

    # sample output artifact: evidence-linked visit report for the case window
    win = prof["report_request"]
    rep = report.build(p["pet_id"], date.fromisoformat(win["from"]), date.fromisoformat(win["to"]))
    out = ARTIFACTS / "case" / case.name
    out.mkdir(parents=True, exist_ok=True)
    (out / "visit_report.md").write_text(rep["markdown"])
    (out / "visit_report.pdf").write_bytes(storage.get_bytes(config.GCS_BUCKET_FILES, rep["pdf_key"]))
    n_events = q("SELECT count(*) AS n FROM events WHERE pet_id=%s", (p["pet_id"],), one=True)["n"]
    log.info("%s: events in DB=%d  visit report -> %s (+ %s)", case.name, n_events,
             storage.uri(config.GCS_BUCKET_FILES, rep["pdf_key"]), out / "visit_report.pdf")
    return {"case": case.name, **snap, "pet_id": p["pet_id"], "caregivers": [c["user_id"] for c in carers],
            "messages": decisions, "events_in_db": n_events, "report_id": rep["report_id"],
            "report_pdf": storage.uri(config.GCS_BUCKET_FILES, rep["pdf_key"]), "seconds": round(time.time() - t0, 1)}


def main():
    t0 = time.time()
    apply_schema()
    storage.ensure_buckets()
    results = [seed_case(c) for c in CASES]
    # the first case's report also at the old paths (README, earlier milestones)
    first = ARTIFACTS / "case" / CASES[0].name
    for f in ("visit_report.md", "visit_report.pdf"):
        (ARTIFACTS / "case" / f).write_bytes((first / f).read_bytes())
    (ARTIFACTS / "case" / "case_ingest.json").write_text(json.dumps({
        "step": "case-ingest", **{k: v for k, v in results[0].items() if k != "seconds"}, "cases": results,
        "storage_backend": config.STORAGE_BACKEND, "transcripts": "google-stt" if USE_ASR else "gold",
        "seconds": round(time.time() - t0, 1)}, indent=2, default=str))


if __name__ == "__main__":
    main()
