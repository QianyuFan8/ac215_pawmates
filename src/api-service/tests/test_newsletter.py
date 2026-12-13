"""Newsletter radius -> search area (no network):  cd src/api-service && uv run pytest"""
from app.routers.misc import merge_news, news_queries, news_scope


def test_5_miles_requires_the_town_name():
    qs = news_queries("Boston", "MA", "Massachusetts", 5)
    assert qs == ['pet adoption event "Boston" MA', 'animal shelter "Boston" MA', 'cats "Boston" MA']
    assert news_scope(5) == "town only"


def test_10_miles_is_town_and_state():
    assert news_queries("Boston", "MA", "Massachusetts", 10) == [
        "pet adoption event Boston MA", "animal shelter Boston MA", "cats Boston MA"]


def test_25_miles_adds_state_wide_searches():
    qs = news_queries("Boston", "MA", "Massachusetts", 25)
    assert qs[:3] == news_queries("Boston", "MA", "Massachusetts", 10)
    assert qs[3:] == ["pet adoption event Massachusetts", "animal shelter Massachusetts"]
    assert news_scope(25) == "town and the whole state"


def test_each_radius_gives_a_different_search():
    assert len({tuple(news_queries("Boston", "MA", "Massachusetts", r)) for r in (5, 10, 25)}) == 3


def _items(tag, n):
    return [{"title": f"{tag} story {i} - Outlet", "link": f"{tag}{i}"} for i in range(n)]


def test_merge_takes_turns_so_every_search_contributes():
    out = merge_news([_items("a", 40), _items("b", 40), _items("c", 3)], limit=30)
    assert [i["link"] for i in out[:6]] == ["a0", "b0", "c0", "a1", "b1", "c1"]
    assert len(out) == 30 and {i["link"][0] for i in out} == {"a", "b", "c"}


def test_merge_drops_the_same_story_from_another_outlet():
    out = merge_news([[{"title": "Adoption day - WWLP", "link": "1"}], [{"title": "Adoption day - Patch", "link": "2"}]])
    assert [i["link"] for i in out] == ["1"]


RSS = ('<?xml version="1.0"?><rss><channel><item><title>Adoption day - Globe</title><link>https://x/1</link>'
       '<pubDate>Mon, 09 Nov 2026 10:00:00 GMT</pubDate><source>Globe</source></item></channel></rss>')


class _Resp:
    def __init__(self, text, url="https://news.google.com/rss", status=200, data=None):
        self.text, self.url, self.status_code, self._data = text, url, status, data

    def json(self):
        return self._data


def _fake_get(feed):
    def get(url, timeout=None, follow_redirects=False):
        if "zippopotam" in url:
            return _Resp("", data={"places": [{"place name": "Boston", "state abbreviation": "MA", "state": "Massachusetts"}]})
        return feed(url, follow_redirects)
    return get


def test_feeds_follow_redirects(monkeypatch):
    from app.routers import misc
    seen = []
    monkeypatch.setattr(misc.httpx, "get", _fake_get(lambda url, fr: seen.append(fr) or _Resp(RSS)))
    items = misc._fetch_news("02115", 10)
    assert items and items[0]["title"] == "Adoption day - Globe" and all(seen)


def test_failed_feed_is_logged_with_status_and_final_url(monkeypatch, caplog):
    import logging
    from app.routers import misc
    html = _Resp("<html>Before you continue to Google", url="https://consent.google.com/ml?continue=x", status=200)
    monkeypatch.setattr(misc.httpx, "get", _fake_get(lambda url, fr: html))
    with caplog.at_level(logging.WARNING, logger="betterpaws"):
        assert misc._fetch_news("02115", 10) == []
    ev = [r.fields for r in caplog.records if getattr(r, "fields", {}).get("event") == "news_feed_failed"]
    # Google: the first refused feed stops the rest (they would fail the same way); then Bing tries every query
    assert [e["host"] for e in ev] == ["news.google.com"] + ["www.bing.com"] * 3
    assert ev[0]["status"] == 200 and ev[0]["final_url"].startswith("https://consent.google.com")


def test_empty_result_is_not_cached(monkeypatch):
    from app.routers import misc
    writes = []

    def fake_q(sql, params=(), one=False):
        if sql.lstrip().startswith("INSERT"):
            writes.append(params)
        return None if one else []
    monkeypatch.setattr(misc, "q", fake_q)
    monkeypatch.setattr(misc, "_fetch_news", lambda z, r: [])
    assert misc.newsletter(zip="02115", radius=10)["items"] == [] and writes == []
    monkeypatch.setattr(misc, "_fetch_news", lambda z, r: [{"title": "t"}])
    misc.newsletter(zip="02115", radius=10)
    assert len(writes) == 1
