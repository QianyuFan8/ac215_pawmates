"""Pipeline step 4 - case-ingest: schema (if missing) -> demo user/pet -> each voice note of the case is
stored (raw audio -> Cloud Storage / local volume), transcribed (gold or Speech-to-Text), run through the
Record & Reconcile agent into Postgres -> visit report PDF for the case window.

    local:      part of `docker compose up` (service case-ingest)
    Cloud Run:  gcloud run jobs execute betterpaws-seed --wait   (created by src/deployment/deploy_cloudrun.sh seed)
Outputs ($ARTIFACTS_DIR): case/case_ingest.json (snapshot id, per-message decisions), case/visit_report.pdf/.md,
logs/case-ingest.log
Env:
    SEED_CASE=case01      case folder under $DATA_DIR/observations (text-only cases have no audio: messages are typed notes)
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
import sys

from .. import config, report, storage, stt
from ..agent import pipeline
from ..agent.pg_store import PgStore
from ..db import J, pool, q
from ..routers.observations import save_message, store_audio

CASE = Path(config.DATA_DIR) / "observations" / os.getenv("SEED_CASE", "case01")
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


# 001/002 create the tables and seed groups on an empty database; 003+ are idempotent migrations that also
# bring an existing database (e.g. Cloud SQL created before them) up to date, so they run every time
FIRST_MIGRATION = "003"


def apply_schema():
    fresh = not q("SELECT to_regclass('public.users') AS t", one=True)["t"]
    with pool().connection() as conn:
        for f in sorted(Path(config.SCHEMA_DIR).glob("*.sql")):
            if fresh or f.name >= FIRST_MIGRATION:
                conn.execute(f.read_text())
                log.info("applied schema %s", f.name)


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
            ("DELETE FROM messages WHERE pet_id=%s", 1),
            ("DELETE FROM reports WHERE pet_id=%s", 1),
            ("DELETE FROM baseline_measurements WHERE pet_id=%s", 1),
        ]:
            conn.execute(sql, (pet_id,) * n)
        if audio:
            conn.execute("DELETE FROM audio_files WHERE audio_id = ANY(%s)", (audio,))
    log.info("reset: deleted the observation records of %s (%d audio rows)", pet_id, len(audio))


def main():
    t0 = time.time()
    snap = snapshot_id(CASE, "case")
    log.info("case=%s snapshot=%s files=%d storage=%s stt=%s", CASE.name, snap["snapshot_id"], snap["files"],
             config.STORAGE_BACKEND, "google" if USE_ASR else "gold transcripts")
    apply_schema()
    storage.ensure_buckets()
    prof = json.load(open(CASE / "pet_profile.json"))
    u, p = prof["user"], prof["pet"]
    decisions = []
    if RESET:
        reset_pet(p["pet_id"])
    if q("SELECT 1 FROM messages WHERE pet_id=%s LIMIT 1", (p["pet_id"],)):
        log.info("case already in the database - skipping replay (docker compose down -v to start clean)")
    else:
        q("""INSERT INTO users(user_id, display_name, zip_code, interests) VALUES (%s,%s,%s,%s)
             ON CONFLICT DO NOTHING""", (u["user_id"], u["display_name"], u["zip_code"], ["ckd", "senior"]))
        q("""INSERT INTO pets(pet_id, owner_id, name, species, breed, sex, birth_date, conditions, care_plan)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
          (p["pet_id"], u["user_id"], p["name"], p["species"], p["breed"], p["sex"], p["birth_date"],
           J(p["conditions"]), J(p["care_plan_from_vet"])))
        q("""INSERT INTO pet_caregivers(pet_id, user_id, role, relation) VALUES (%s,%s,'owner','owner')
             ON CONFLICT DO NOTHING""", (p["pet_id"], u["user_id"]))
        for b in p["baseline_measurements"]:
            q("INSERT INTO baseline_measurements(pet_id, m_type, value, unit, measured_on, source) VALUES (%s,%s,%s,%s,%s,%s)",
              (p["pet_id"], b["type"], b["value"], b["unit"], b["measured_on"], b["source"]))

        mpath = CASE / "audio_manifest.jsonl"
        manifest = {r["message_id"]: r for r in map(json.loads, open(mpath))} if mpath.exists() else {}
        gold_res = {c["message_id"]: c.get("gold_resolution") for c in map(json.loads, open(CASE / "clarifications_gold.jsonl"))}
        store = PgStore()
        for line in open(CASE / "messages.jsonl"):
            m = json.loads(line)
            ts = datetime.fromisoformat(m["submitted_at"])
            text, model, conf, aid = m["transcript"], "gold", None, None
            has_audio = m.get("modality") == "audio" and m.get("audio_file") and (CASE / m["audio_file"]).exists()
            if has_audio:
                audio = (CASE / m["audio_file"]).read_bytes()
                mf = manifest.get(m["message_id"], {})
                aid, uri = store_audio(m["message_id"], p["pet_id"], ts, audio, mf.get("duration_s"), mf.get("sample_rate"))
                if USE_ASR:
                    a = stt.transcribe(audio, uri, phrases=config.STT_PHRASES + [p["name"]])
                    text, model, conf = a["text"], a["model"], a.get("confidence")
            save_message(m["message_id"], p["pet_id"], ts, "audio" if has_audio else "text", text, aid, m["reply_to"],
                         model if has_audio else None, conf, user_id=u["user_id"])
            res = pipeline.process_message(store, {"message_id": m["message_id"], "pet_id": p["pet_id"], "transcript": text,
                                                   "submitted_at": ts, "reply_to": m["reply_to"],
                                                   "user_id": u["user_id"], "author_name": u["display_name"]},
                                           auto_confirm=(RESOLVE == "gold"))
            for it in res.get("items", []):
                if it.get("decision") == "conflict" and RESOLVE == "gold" and gold_res.get(m["message_id"]):
                    pipeline.resolve_pending(store, it["pending_id"], gold_res[m["message_id"]],
                                             {"message_id": m["message_id"], "pet_id": p["pet_id"], "user_id": u["user_id"]})
                    res["status"] = "done"
            q("UPDATE messages SET status=%s WHERE message_id=%s", (res["status"], m["message_id"]))
            dec = [i.get("decision") for i in res.get("items", [])] or ["query"]
            decisions.append({"message_id": m["message_id"], "audio": storage.uri(config.GCS_BUCKET_AUDIO, storage.audio_key(
                p["pet_id"], m["message_id"], ts)) if has_audio else None, "status": res["status"], "decisions": dec,
                "answer": res.get("answer", {}).get("text")})
            log.info("%s %-20s %s", m["message_id"], res["status"], dec)

    # sample output artifact: evidence-linked visit report for the case window
    win = prof["report_request"]
    from datetime import date
    rep = report.build(p["pet_id"], date.fromisoformat(win["from"]), date.fromisoformat(win["to"]))
    (ARTIFACTS / "case").mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "case" / "visit_report.md").write_text(rep["markdown"])
    (ARTIFACTS / "case" / "visit_report.pdf").write_bytes(storage.get_bytes(config.GCS_BUCKET_FILES, rep["pdf_key"]))
    n_events = q("SELECT count(*) AS n FROM events WHERE pet_id=%s", (p["pet_id"],), one=True)["n"]
    (ARTIFACTS / "case" / "case_ingest.json").write_text(json.dumps({
        "step": "case-ingest", "case": CASE.name, **snap, "storage_backend": config.STORAGE_BACKEND,
        "transcripts": "google-stt" if USE_ASR else "gold", "messages": decisions, "events_in_db": n_events,
        "report_id": rep["report_id"], "report_pdf": storage.uri(config.GCS_BUCKET_FILES, rep["pdf_key"]),
        "seconds": round(time.time() - t0, 1)}, indent=2, default=str))
    log.info("events in DB=%d  visit report -> %s (+ artifacts/case/visit_report.pdf)", n_events,
             storage.uri(config.GCS_BUCKET_FILES, rep["pdf_key"]))


if __name__ == "__main__":
    main()
