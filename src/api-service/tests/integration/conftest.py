"""Shared by the tests that need a real Postgres (TEST_DATABASE_URL): each module gets the database WIPED and
rebuilt from db/init/*.sql, four users (Rita, Dan, Sam, Lee) and an `api(user, method, path, ...)` caller that sends
X-User-Id like the web app's user switcher. The agent runs rule-based (no LLM)."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DB = os.getenv("TEST_DATABASE_URL", "")
INIT = Path(__file__).resolve().parents[4] / "db" / "init"


@pytest.fixture(scope="module")
def api():
    if not DB:
        pytest.skip("set TEST_DATABASE_URL to a scratch database to run")
    import psycopg

    from app import config, db, llm
    with psycopg.connect(DB, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for f in sorted(INIT.glob("*.sql")):
            conn.execute(f.read_text())
        conn.execute((INIT / "003_multi_caregiver.sql").read_text())      # migrations must be re-runnable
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
