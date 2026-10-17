import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

KB_DIR = os.getenv("KB_DIR", "/srv/kb/docs")
ARTIFACTS = Path(os.getenv("ARTIFACTS_DIR", "/artifacts"))


def logger(step: str) -> logging.Logger:
    """Logs go to stdout (docker compose logs) AND artifacts/logs/<step>.log (evidence for the report)."""
    (ARTIFACTS / "logs").mkdir(parents=True, exist_ok=True)
    log = logging.getLogger(step)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter(f"%(asctime)s [{step}] %(levelname)s %(message)s", "%Y-%m-%dT%H:%M:%S")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(ARTIFACTS / "logs" / f"{step}.log")):
        h.setFormatter(fmt)
        log.addHandler(h)
    return log


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False))
    return path
