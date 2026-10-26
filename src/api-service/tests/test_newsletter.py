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
