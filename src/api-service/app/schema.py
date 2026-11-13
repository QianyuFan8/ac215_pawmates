"""Which schema files exist, which are recorded as applied, and applying the missing ones.

Why a module of its own: three callers need part of this and none should pull in the others.
`app.scripts.migrate` applies migrations, `/health/ready` only reads what is applied, and
`app.scripts.seed` applies them before loading a demo case. Nothing here runs on import, and the
application never migrates on startup - see `app/scripts/migrate.py`.

    001_schema.sql, 002_seed_groups.sql   build a database from nothing; skipped on a database that
                                          already has tables, because they are not idempotent
    003_* and later                       idempotent migrations that also bring an existing database
                                          (Cloud SQL created before them) up to date

`schema_migrations` records every file applied, with the sha256 of its text, so a deployment can tell
whether the database matches the code. A database migrated before this table existed is back-filled on
first contact: files below MIGRATION_START are demonstrably applied if the tables they create exist.
"""
import hashlib
import logging
from pathlib import Path

from . import config

log = logging.getLogger("betterpaws")

MIGRATION_START = "003"      # the first file that is an idempotent migration rather than a fresh build

REGISTRY = """CREATE TABLE IF NOT EXISTS schema_migrations (
    filename   TEXT PRIMARY KEY,
    sha256     TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)"""


def files() -> list[Path]:
    return sorted(Path(config.SCHEMA_DIR).glob("*.sql"))


def required() -> list[Path]:
    """The migrations this code needs: every file from MIGRATION_START onwards that ships with it."""
    return [f for f in files() if f.name >= MIGRATION_START]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_fresh(conn) -> bool:
    return conn.execute("SELECT to_regclass('public.users') AS t").fetchone()["t"] is None


def _ensure_registry(conn) -> None:
    conn.execute(REGISTRY)


def _registry(conn) -> dict[str, str] | None:
    """What the registry records, or None when the table does not exist yet. Reads only: `status()` is
    called by /health/ready, and a readiness probe must never write."""
    if conn.execute("SELECT to_regclass('public.schema_migrations') AS t").fetchone()["t"] is None:
        return None
    return {r["filename"]: r["sha256"]
            for r in conn.execute("SELECT filename, sha256 FROM schema_migrations").fetchall()}


def _backfill(conn) -> None:
    """A database that predates the registry: everything below MIGRATION_START is already applied, because
    the tables those files create are present. Recorded so the registry tells the truth from now on.
    Only called while applying migrations, never from status()."""
    if conn.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"]:
        return
    for f in files():
        if f.name < MIGRATION_START:
            conn.execute("INSERT INTO schema_migrations(filename, sha256) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                         (f.name, sha(f)))


def status(conn) -> dict:
    """Read-only view of where the database stands relative to this code."""
    fresh = _is_fresh(conn)
    rows = _registry(conn)
    if rows is None:
        # No registry. On an existing database the fresh-build files demonstrably ran (their tables are
        # there); the migrations are unrecorded, so treat them as not applied.
        done = {} if fresh else {f.name: sha(f) for f in files() if f.name < MIGRATION_START}
    else:
        done = rows
    missing = [f.name for f in required() if f.name not in done]
    changed = [f.name for f in required() if f.name in done and done[f.name] != sha(f)]
    return {"fresh": fresh, "applied": sorted(done), "missing": missing, "changed": changed,
            "ok": not fresh and not missing}


def pending(conn) -> list[Path]:
    """Files that still have to run: everything on a fresh database, otherwise the unrecorded migrations."""
    st = status(conn)
    if st["fresh"]:
        return files()
    done = set(st["applied"])
    return [f for f in required() if f.name not in done]


def apply_pending(conn) -> list[str]:
    """Apply and record each pending file. Postgres DDL is transactional, so a file lands whole or not at all.
    This is the only function here that writes."""
    todo = pending(conn)
    _ensure_registry(conn)
    if not _is_fresh(conn):
        _backfill(conn)
    out = []
    for f in todo:
        conn.execute(f.read_text())
        conn.execute("""INSERT INTO schema_migrations(filename, sha256) VALUES (%s,%s)
                        ON CONFLICT (filename) DO UPDATE SET sha256=EXCLUDED.sha256, applied_at=now()""",
                     (f.name, sha(f)))
        log.info("applied schema %s", f.name)
        out.append(f.name)
    return out
