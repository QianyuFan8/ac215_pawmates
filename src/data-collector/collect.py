"""Pipeline step 0 - data-collector: gather + validate the raw care sources and publish a versioned raw snapshot.

in : $SOURCES_CSV      knowledge_base/sources.csv (one row per source page: doc_id, URL, publisher, topic, ...)
     COLLECT_MODE=curated (default)  copy the curated pages from $KB_SOURCE_DIR (knowledge_base/docs/*.md)
     COLLECT_MODE=full_text          fetch each publisher page live (local use only: check each site's terms)
out: $ARTIFACTS_DIR/raw/kb/*.md            collected raw files = the input of data-processor
     $ARTIFACTS_DIR/raw/manifest.json      snapshot id + per-file sha256, words, URL, validation result
     $ARTIFACTS_DIR/logs/data-collector.log
     gs://$GCS_BUCKET/kb/docs/ and gs://$GCS_BUCKET/snapshots/<snapshot id>/   only when STORAGE_BACKEND=gcs
"""
import csv
import hashlib
import json
import logging
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

SOURCES_CSV = Path(os.getenv("SOURCES_CSV", "/srv/knowledge_base/sources.csv"))
KB_SOURCE_DIR = Path(os.getenv("KB_SOURCE_DIR", "/srv/knowledge_base/docs"))
ARTIFACTS = Path(os.getenv("ARTIFACTS_DIR", "/artifacts"))
MODE = os.getenv("COLLECT_MODE", "curated")
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")
GCS_BUCKET = os.getenv("GCS_BUCKET", "")
REQUIRED = ("doc_id", "title", "publisher", "source_url", "topic", "species", "content_type")


def logger() -> logging.Logger:
    (ARTIFACTS / "logs").mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("data-collector")
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [data-collector] %(levelname)s %(message)s", "%Y-%m-%dT%H:%M:%S")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(ARTIFACTS / "logs" / "data-collector.log")):
        h.setFormatter(fmt)
        log.addHandler(h)
    return log


def snapshot_id(directory: Path, pattern: str = "*.md", prefix: str = "kb") -> str:
    """Same algorithm as data-processor and tools/data_version.py: sha256 over (relative path, file sha256)."""
    files = sorted(p for p in directory.rglob(pattern)
                   if p.is_file() and not any(part.startswith(".") for part in p.relative_to(directory).parts))
    h = hashlib.sha256()
    for p in files:
        h.update(str(p.relative_to(directory)).encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return f"{prefix}-{h.hexdigest()[:12]}"


def front_matter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    return (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, text)


def validate(row: dict, text: str) -> list[str]:
    """Problems with one collected file, checked against its sources.csv row."""
    meta, body = front_matter(text)
    errs = [f"missing front-matter field '{k}'" for k in REQUIRED if not meta.get(k)]
    for k in ("doc_id", "source_url"):
        if meta.get(k) and str(meta[k]) != row[k]:
            errs.append(f"{k} '{meta[k]}' does not match sources.csv '{row[k]}'")
    if not re.search(r"^##\s", body, re.M):
        errs.append("no '## ' section headings (data-processor chunks by section)")
    if len(body.split()) < 50:
        errs.append(f"body too short ({len(body.split())} words)")
    return errs


def collect(rows: list[dict], out: Path) -> list[dict]:
    if out.exists():
        shutil.rmtree(out)                  # the raw folder always equals exactly one snapshot
    out.mkdir(parents=True)
    if MODE == "full_text":
        import fetch_full_text
        fetch_full_text.fetch(rows, out)
    else:
        for r in rows:
            src = KB_SOURCE_DIR / Path(r["file"]).name
            if src.exists():
                shutil.copy2(src, out / src.name)
    files = []
    for r in rows:
        p = out / f"{r['doc_id']}.md"
        text = p.read_text(encoding="utf-8") if p.exists() else ""
        errs = validate(r, text) if text else ["file not collected"]
        files.append({"doc_id": r["doc_id"], "file": p.name, "source_url": r["source_url"], "publisher": r["publisher"],
                      "content_type": front_matter(text)[0].get("content_type") if text else None,
                      "words": len(front_matter(text)[1].split()) if text else 0,
                      "sha256": hashlib.sha256(text.encode()).hexdigest()[:16] if text else None, "errors": errs})
    return files


def upload(out: Path, snap: str, log: logging.Logger) -> str | None:
    if STORAGE_BACKEND != "gcs":
        return None
    from google.cloud import storage
    bucket = storage.Client().bucket(GCS_BUCKET)
    for p in sorted(out.glob("*.md")):
        bucket.blob(f"kb/docs/{p.name}").upload_from_filename(str(p), content_type="text/markdown")  # bucket is versioned
        try:   # frozen copy per snapshot, written once
            bucket.blob(f"snapshots/{snap}/{p.name}").upload_from_filename(str(p), content_type="text/markdown",
                                                                           if_generation_match=0)
        except Exception as e:
            if "412" not in str(e) and "Precondition" not in str(e):
                raise
    log.info("uploaded to gs://%s/kb/docs/ and gs://%s/snapshots/%s/", GCS_BUCKET, GCS_BUCKET, snap)
    return f"gs://{GCS_BUCKET}/snapshots/{snap}/"


def main():
    log = logger()
    rows = list(csv.DictReader(open(SOURCES_CSV, encoding="utf-8")))
    log.info("sources=%s rows=%d mode=%s", SOURCES_CSV, len(rows), MODE)
    out = ARTIFACTS / "raw" / "kb"
    files = collect(rows, out)
    bad = [f for f in files if f["errors"]]
    for f in bad:
        log.error("%s: %s", f["doc_id"], "; ".join(f["errors"]))
    snap = snapshot_id(out)
    manifest = {"step": "data-collector", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "mode": MODE, "snapshot_id": snap, "files": len(list(out.glob("*.md"))), "sources": len(rows),
                "words": sum(f["words"] for f in files), "invalid": len(bad), "per_file": files}
    manifest["gcs_snapshot"] = upload(out, snap, log) if not bad else None
    (ARTIFACTS / "raw" / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    log.info("collected %d files (%d words) -> %s  snapshot=%s  invalid=%d", manifest["files"], manifest["words"],
             out, snap, len(bad))
    if bad:
        raise SystemExit(f"{len(bad)} source file(s) failed validation; see {ARTIFACTS / 'logs' / 'data-collector.log'}")


if __name__ == "__main__":
    main()
