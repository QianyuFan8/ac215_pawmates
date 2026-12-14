"""Pet Care News against a REAL Postgres: concurrent cold requests for one ZIP and area build the feed once
(advisory lock), and the cached feed is shared. Feeds are stubbed; no model (rules fallback). Skipped unless
TEST_DATABASE_URL is set; the database is WIPED (see conftest.py)."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

RAW = [{"title": "Animal Rescue League of Boston hosts holiday adoption event - WCVB",
        "link": "https://www.wcvb.com/article/arl/1", "source": "WCVB", "domain": "wcvb.com", "kind": "local",
        "published": time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())}]
PLACE = {"city": "Boston", "state": "MA", "state_name": "Massachusetts"}


def test_concurrent_cold_requests_build_the_feed_once(api, monkeypatch):
    from app.routers import misc
    calls, lock = [], threading.Lock()

    def slow_fetch(zip_code, scope):
        with lock:
            calls.append(zip_code)
        time.sleep(1.5)
        return PLACE, [dict(r) for r in RAW]
    monkeypatch.setattr(misc, "_fetch_news", slow_fetch)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: misc.news_feed("02115", "city"), range(4)))
    assert len(calls) == 1
    titles = {tuple(a["title"] for a in feed["articles"]) for feed, *_ in results}
    assert titles == {("Animal Rescue League of Boston hosts holiday adoption event",)}
    assert sum(1 for _, _, cached, _ in results if cached) == 3


def test_api_returns_updated_at_and_sections(api, monkeypatch):
    from app.routers import misc
    monkeypatch.setattr(misc, "_fetch_news", lambda z, s: (PLACE, [dict(r) for r in RAW]))
    r = api("u_rita", "GET", "/api/newsletter?zip=02116&scope=near")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["area"] == "Boston, MA" and body["updated_at"] and body["important"] == []
    assert [a["title"] for a in body["local"]] == ["Animal Rescue League of Boston hosts holiday adoption event"]
