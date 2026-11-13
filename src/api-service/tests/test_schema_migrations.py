"""The migration registry and the readiness endpoint, without a database.

Both exist because a release shipped code needing 003_multi_caregiver.sql to a Cloud SQL database that
never got it: /health stayed 200 while every database route returned 500.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, schema

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def schema_dir(monkeypatch):
    """SCHEMA_DIR defaults to /srv/db, the path inside the container. Point it at the repository so these
    tests read the real migration files rather than an empty directory."""
    monkeypatch.setattr(config, "SCHEMA_DIR", str(REPO / "db" / "init"))


class FakeConn:
    """Just enough of a psycopg connection: remembers the registry rows and the SQL it was given."""

    def __init__(self, users_table=True, registry=None, has_registry_table=None):
        self.users_table = users_table
        self.registry = dict(registry or {})
        # None -> the table exists iff some rows were handed in, which is how a pre-registry database looks
        self.has_registry_table = bool(registry) if has_registry_table is None else has_registry_table
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append(sql.strip().split("\n")[0])
        s = " ".join(sql.split())
        if "to_regclass('public.users')" in s:
            return _Row({"t": "users" if self.users_table else None})
        if "to_regclass('public.schema_migrations')" in s:
            return _Row({"t": "schema_migrations" if self.has_registry_table else None})
        if s.startswith("CREATE TABLE IF NOT EXISTS schema_migrations"):
            self.has_registry_table = True
            return _Row(None)
        if "count(*) AS n FROM schema_migrations" in s:
            return _Row({"n": len(self.registry)})
        if "SELECT filename, sha256 FROM schema_migrations" in s:
            return _Rows([{"filename": k, "sha256": v} for k, v in self.registry.items()])
        if s.startswith("INSERT INTO schema_migrations"):
            self.registry[params[0]] = params[1]
            return _Row(None)
        return _Row(None)


class _Row:
    def __init__(self, row): self._row = row
    def fetchone(self): return self._row
    def fetchall(self): return [self._row] if self._row else []


class _Rows:
    def __init__(self, rows): self._rows = rows
    def fetchall(self): return self._rows
    def fetchone(self): return self._rows[0] if self._rows else None


def test_required_is_only_migrations_not_the_fresh_build():
    names = [f.name for f in schema.required()]
    assert names, "no migration files found - is SCHEMA_DIR right?"
    assert all(n >= schema.MIGRATION_START for n in names)
    assert not any(n.startswith(("001", "002")) for n in names), "001/002 build a fresh DB, they are not migrations"


def test_existing_database_is_backfilled_and_reports_the_missing_migration():
    """Production today: tables exist, no registry, 003 never applied."""
    conn = FakeConn(users_table=True, registry={})
    st = schema.status(conn)
    assert st["fresh"] is False
    assert "003_multi_caregiver.sql" in st["missing"]
    assert st["ok"] is False
    assert any(n.startswith("001") for n in st["applied"]), "001 should be back-filled as already applied"


def test_a_database_with_everything_applied_is_ok():
    conn = FakeConn(users_table=True,
                    registry={f.name: schema.sha(f) for f in schema.files()})
    st = schema.status(conn)
    assert st["missing"] == [] and st["changed"] == [] and st["ok"] is True


def test_an_edited_migration_is_reported_as_changed():
    conn = FakeConn(users_table=True, registry={f.name: "stale" for f in schema.files()})
    st = schema.status(conn)
    assert "003_multi_caregiver.sql" in st["changed"]


def test_a_fresh_database_is_never_ok_until_migrated():
    conn = FakeConn(users_table=False, registry={})
    st = schema.status(conn)
    assert st["fresh"] is True and st["ok"] is False
    assert [f.name for f in schema.pending(conn)] == [f.name for f in schema.files()], "a fresh DB runs every file"


def test_status_never_writes(monkeypatch):
    """A readiness probe calls status() on every request; it must not INSERT or CREATE anything."""
    conn = FakeConn(users_table=True, registry={})
    schema.status(conn)
    writes = [q for q in conn.executed if q.upper().startswith(("INSERT", "CREATE", "UPDATE", "DELETE", "ALTER"))]
    assert writes == [], f"status() wrote to the database: {writes}"


def test_apply_pending_records_what_it_applied():
    conn = FakeConn(users_table=True, registry={})
    applied = schema.apply_pending(conn)
    assert "003_multi_caregiver.sql" in applied
    assert schema.status(conn)["ok"] is True
    assert schema.apply_pending(conn) == [], "a second run applies nothing"


# ----------------------------------------------------------------- /health and /health/ready
@pytest.fixture
def client(monkeypatch):
    from app import main
    return TestClient(main.app), main


def test_health_stays_lightweight_and_touches_no_database(client, monkeypatch):
    c, main = client
    def boom():
        raise AssertionError("/health must not open a database connection")
    monkeypatch.setattr(main, "pool", boom)
    r = c.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_ready_is_503_when_the_database_is_unreachable(client, monkeypatch):
    c, main = client
    def boom():
        raise OSError("could not connect")
    monkeypatch.setattr(main, "pool", boom)
    r = c.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["db"] == "unreachable"


def test_ready_is_503_and_names_the_missing_migration(client, monkeypatch):
    c, main = client
    monkeypatch.setattr(main, "pool", lambda: _PoolOf(FakeConn(users_table=True, registry={})))
    r = c.get("/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["schema"] == "behind" and "003_multi_caregiver.sql" in body["missing"]
    assert "migrate" in body["hint"]


def test_ready_is_200_when_the_schema_is_current(client, monkeypatch):
    conn = FakeConn(users_table=True, registry={f.name: schema.sha(f) for f in schema.files()})
    c, main = client
    monkeypatch.setattr(main, "pool", lambda: _PoolOf(conn))
    r = c.get("/health/ready")
    assert r.status_code == 200 and r.json() == {"ok": True, "db": "ok", "schema": "current",
                                                 "applied": sorted(conn.registry)}


class _PoolOf:
    def __init__(self, conn): self._conn = conn
    def connection(self):
        conn = self._conn
        class _Ctx:
            def __enter__(self): return conn
            def __exit__(self, *a): return False
        return _Ctx()
