"""Shared by the tests that need a real Postgres (TEST_DATABASE_URL): each module gets the database WIPED and
rebuilt from db/init/*.sql, four users (Rita, Dan, Sam, Lee) and an `api(user, method, path, ...)` caller that sends
X-User-Id like the web app's user switcher. The agent runs rule-based (no LLM)."""
import os
from pathlib import Path
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

DB = os.getenv("TEST_DATABASE_URL", "")
INIT = Path(__file__).resolve().parents[4] / "db" / "init"


def _refuse_if_not_a_scratch_database(url: str) -> None:
    """This module runs DROP SCHEMA public CASCADE. One mistyped export would destroy a real database, so
    the URL has to look like a throwaway one: the database name must end in _test (or be exactly
    'betterpaws_test'), and a Cloud SQL socket is refused outright."""
    bad = []
    if "/cloudsql/" in url or "cloudsql" in (urlparse(url).hostname or ""):
        bad.append("points at a Cloud SQL instance")
    name = urlparse(url).path.lstrip("/").split("?")[0]
    if not name:
        bad.append("has no database name")
    elif not name.endswith("_test"):
        bad.append(f"database {name!r} does not end in '_test'")
    if bad:
        pytest.exit(
            "TEST_DATABASE_URL looks like it could be a real database and these tests DROP the schema.\n"
            + "\n".join(f"  - {b}" for b in bad)
            + "\nUse a disposable database, e.g. postgresql://betterpaws:betterpaws@localhost:5432/betterpaws_test",
            returncode=4)


@pytest.fixture(scope="module")
def api():
    if not DB:
        pytest.skip("set TEST_DATABASE_URL to a scratch database to run")
    _refuse_if_not_a_scratch_database(DB)
    import psycopg

    from app import config, db, llm
    with psycopg.connect(DB, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for f in sorted(INIT.glob("*.sql")):
            conn.execute(f.read_text())
        for m in ("003_multi_caregiver.sql", "006_conversations.sql"):        # migrations must be re-runnable
            conn.execute((INIT / m).read_text())
        conn.execute("""INSERT INTO users(user_id, display_name, zip_code) VALUES
                        ('u_rita','Rita','02115'), ('u_dan','Dan','02115'), ('u_sam','Sam',NULL), ('u_lee','Lee',NULL)""")
    old_url, old_pool, old_avail = config.DATABASE_URL, db._pool, llm.available
    config.DATABASE_URL, db._pool, llm.available = DB, None, lambda: False
    from app.main import app
    client = TestClient(app)

    def call(user, method, path, **kw):
        return client.request(method, path, headers={"X-User-Id": user}, **kw)
    yield call
    db.pool().close()
    config.DATABASE_URL, db._pool, llm.available = old_url, old_pool, old_avail
