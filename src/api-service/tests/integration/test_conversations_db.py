"""Ask conversations against a REAL Postgres: the 005 migration, paging, deleting and who can see what.
bp-rag is stubbed. Skipped unless TEST_DATABASE_URL is set; the database is WIPED (see conftest.py):

    TEST_DATABASE_URL=postgresql://betterpaws:betterpaws@localhost:5432/bp_test uv run pytest tests/integration -v
"""
from pathlib import Path

import httpx
import pytest

MIGRATION = Path(__file__).resolve().parents[4] / "db" / "init" / "006_conversations.sql"


@pytest.fixture(autouse=True)
def rag(monkeypatch):
    from app.routers import misc

    def post(url, json=None, headers=None, timeout=None):
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"answer": f"About: {json['question']}", "sufficient": True,
                                    "citations": [{"n": 1, "title": "Hydration", "publisher": "Cornell", "url": "https://x"}]})
    monkeypatch.setattr(misc.httpx, "post", post)
    monkeypatch.setattr(misc, "id_token_headers", lambda url: {})


def _ask(api, user, question, cid=None):
    r = api(user, "POST", "/api/ask", json={"question": question, **({"conversation_id": cid} if cid else {})})
    assert r.status_code == 200, r.text
    return r.json()["conversation_id"]


def test_a_conversation_collects_its_turns_in_order(api):
    cid = _ask(api, "u_rita", "How much water should my cat drink?")
    assert _ask(api, "u_rita", "And in winter?", cid) == cid
    other = _ask(api, "u_rita", "Is my cat too thin?")
    assert other != cid
    convs = api("u_rita", "GET", "/api/conversations").json()
    assert [c["conversation_id"] for c in convs[:2]] == [other, cid]          # most recently used first
    first = next(c for c in convs if c["conversation_id"] == cid)
    assert first["title"] == "How much water should my cat drink?" and first["turns"] == 2
    turns = api("u_rita", "GET", f"/api/conversations/{cid}/turns").json()
    assert [t["question"] for t in turns] == ["How much water should my cat drink?", "And in winter?"]
    assert turns[0]["citations"][0]["title"] == "Hydration"


def test_older_turns_page_backwards(api):
    cid = _ask(api, "u_dan", "q1")
    for i in range(2, 6):
        _ask(api, "u_dan", f"q{i}", cid)
    page = api("u_dan", "GET", f"/api/conversations/{cid}/turns?limit=2").json()
    assert [t["question"] for t in page] == ["q4", "q5"]
    older = api("u_dan", "GET", f"/api/conversations/{cid}/turns?limit=2&before={page[0]['turn_id']}").json()
    assert [t["question"] for t in older] == ["q2", "q3"]


def test_nobody_else_can_read_continue_or_delete_a_conversation(api):
    cid = _ask(api, "u_rita", "private question")
    assert cid not in [c["conversation_id"] for c in api("u_sam", "GET", "/api/conversations").json()]
    assert api("u_sam", "GET", f"/api/conversations/{cid}/turns").status_code == 404
    assert api("u_sam", "POST", "/api/ask", json={"question": "x", "conversation_id": cid}).status_code == 404
    assert api("u_sam", "DELETE", f"/api/conversations/{cid}").status_code == 404
    assert len(api("u_rita", "GET", f"/api/conversations/{cid}/turns").json()) == 1


def test_deleting_a_conversation_removes_its_turns(api):
    from app.db import q
    cid = _ask(api, "u_lee", "to be deleted")
    assert api("u_lee", "DELETE", f"/api/conversations/{cid}").status_code == 200
    assert api("u_lee", "GET", f"/api/conversations/{cid}/turns").status_code == 404
    assert q("SELECT count(*) AS n FROM chat_turns WHERE conversation_id=%s", (cid,), one=True)["n"] == 0


def test_migration_puts_earlier_turns_in_one_conversation_and_reruns_cleanly(api):
    from app.db import q
    q("""INSERT INTO chat_turns(user_id, question, answer) VALUES
         ('u_sam','old 1','a'), ('u_sam','old 2','a')""")                 # as written before 005 existed
    q(MIGRATION.read_text())
    q(MIGRATION.read_text())                                               # a re-run changes nothing
    convs = [c for c in api("u_sam", "GET", "/api/conversations").json() if c["title"] == "Earlier questions"]
    assert len(convs) == 1 and convs[0]["turns"] == 2
    assert q("SELECT count(*) AS n FROM chat_turns WHERE conversation_id IS NULL", one=True)["n"] == 0
