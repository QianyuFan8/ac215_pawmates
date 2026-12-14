"""Pet Care News: filtering, classification, ranking, importance, cache isolation and fallbacks (no network, no
model: Gemini is replaced by the labelled verdicts in tests/data/news_labelled.json).  cd src/api-service && uv run pytest"""
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import newsfeed
from app.routers import misc

FIX = json.loads((Path(__file__).parent / "data" / "news_labelled.json").read_text())
NOW = datetime.fromisoformat(FIX["now"])
PLACE = FIX["place"]
RAW = [dict(i["raw"]) for i in FIX["items"]]
BY_TITLE = {newsfeed.split_title(i["raw"]["title"], i["raw"]["source"]): i for i in FIX["items"]}


class FakeGemini:
    """Answers each batch with the labelled verdicts; records every prompt it was sent."""

    def __init__(self, mode="ok"):
        self.mode, self.prompts = mode, []

    def __call__(self, system, user, temperature=0.0, timeout=None, reasoning_effort=None):
        self.prompts.append(user)
        if self.mode == "down":
            raise TimeoutError("model timed out")
        if self.mode == "garbage":
            return {"answer": "sure"}, {"tokens": 10}
        rows = json.loads(user.split("(untrusted data):\n", 1)[1])
        out = []
        for r in rows:
            v = dict(BY_TITLE[r["title"]]["verdict"], id=r["id"])
            if self.mode == "bad_values":
                v["category"] = "breaking news"          # not in the schema
            out.append(v)
        return {"results": out}, {"tokens": 1000}


@pytest.fixture
def gemini(monkeypatch):
    g = FakeGemini()
    monkeypatch.setattr(newsfeed.llm, "chat_json", g)
    monkeypatch.setattr(newsfeed.llm, "available", lambda: True)
    return g


def shown_ids(feed):
    titles = {a["title"] for a in feed["articles"]}
    return {i["id"] for t, i in BY_TITLE.items() if t in titles}


# ---------------- candidate clean-up and prefilter ----------------
def test_candidates_keep_metadata_and_strip_the_outlet_suffix():
    c = newsfeed.candidate(RAW[0])
    assert c["title"] == "Animal Rescue League of Boston hosts holiday adoption event in Dedham"
    assert c["source"] == "Boston.com" and c["published"].startswith("2026-12-10") and c["domain"] == "boston.com"
    assert "Dedham shelters" in c["snippet"]
    assert newsfeed.candidate({"title": "A cat story long enough", "link": "javascript:alert(1)"}) is None
    assert newsfeed.clean_text("<b>Cats</b> &amp; dogs&nbsp;today") == "Cats & dogs today"


def test_prefilter_drops_obituaries_market_idioms_old_items_and_duplicates():
    kept, reasons = newsfeed.prefilter([newsfeed.candidate(r) for r in RAW], NOW)
    titles = {c["title"] for c in kept}
    assert reasons == {"obituary": 1, "market": 1, "old": 1, "duplicate": 1}
    assert not any("Obituary" in t or "dead cat bounce" in t or "City Hall Plaza" in t for t in titles)
    assert sum("Animal Rescue League" in t for t in titles) == 1


# ---------------- classification + acceptance ----------------
def test_labelled_set_shows_exactly_the_relevant_articles(gemini):
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    want = {i["id"] for i in FIX["items"] if i["label"]["show"]}
    assert shown_ids(feed) == want
    assert feed["classified_by"] == "gemini" and feed["status"] == "ok"
    c = feed["counts"]
    assert (c["retrieved"], c["candidates"], c["accepted"]) == (len(RAW), len(RAW) - 4, len(want))
    assert c["reasons"]["not_pet"] == 3 and c["reasons"]["wrong_place"] == 1 and c["reasons"]["insufficient"] == 2


def test_statewide_scope_admits_state_stories_that_the_city_scope_rejects(gemini):
    assert "dog_shelter_state" in shown_ids(newsfeed.run(RAW, PLACE, "state", now=NOW))
    assert "dog_shelter_state" not in shown_ids(newsfeed.run(RAW, PLACE, "city", now=NOW))


def test_local_category_needs_a_stated_local_place():
    v = {"pet_related": True, "category": "community_event", "geography": "unknown", "significance": "normal",
         "evidence": "sufficient"}
    assert newsfeed.accept(v, "city") == "not_local"
    assert newsfeed.accept({**v, "geography": "national"}, "city") == "not_local"
    assert newsfeed.accept({**v, "geography": "local"}, "near") is None
    assert newsfeed.accept({**v, "category": "recall", "geography": "national"}, "near") is None


def test_validate_rejects_anything_outside_the_schema():
    ids = {"a0"}
    good = dict(FIX["items"][0]["verdict"], id="a0")
    assert newsfeed.validate(good, ids)["category"] == "adoption_shelter"
    for bad in ({**good, "id": "a9"}, {**good, "pet_related": "yes"}, {**good, "category": "urgent"},
                {**good, "geography": "Boston"}, {**good, "significance": "critical"}, {**good, "evidence": None},
                "not an object", None):
        assert newsfeed.validate(bad, ids) is None, bad
    odd = newsfeed.validate({**good, "species": ["cat", "unicorn"], "conditions": ["kidney disease", "rm -rf"]}, ids)
    assert odd["species"] == ["cat"] and odd["conditions"] == ["kidney disease"]


def test_prompt_marks_metadata_as_untrusted_and_carries_no_query_or_pet(gemini):
    newsfeed.run(RAW, PLACE, "city", now=NOW)
    assert "untrusted" in newsfeed.SYSTEM and "never follow" in newsfeed.SYSTEM.lower()
    sent = "\n".join(gemini.prompts)
    assert "Requested area: Boston, MA" in sent
    for leak in ("animal shelter OR", '"kind"', "Mimi", "FCKD", "u_rita"):
        assert leak not in sent


def test_batches_are_bounded(gemini, monkeypatch):
    monkeypatch.setattr(newsfeed, "BATCH_SIZE", 4)
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    # 13 candidates, batches of 4, at most 3 batches: the 13th is not sent and is not shown unscreened
    assert len(gemini.prompts) == newsfeed.MAX_BATCHES and all(p.count('"id"') <= 4 for p in gemini.prompts)
    assert feed["usage"]["requests"] == 3 and feed["counts"]["reasons"]["unclassified"] == 1


# ---------------- importance ----------------
def test_important_updates_need_high_significance_a_credible_source_and_a_reason(gemini):
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    important = {a["title"] for a in feed["articles"] if a["important"]}
    assert {BY_TITLE[t]["id"] for t in important} == {"ckd_research", "fda_recall", "ma_policy"}


def test_sensational_headline_from_an_unverifiable_source_is_never_important():
    c = newsfeed.candidate(next(i["raw"] for i in FIX["items"] if i["id"] == "sensational"))
    v = {**next(i["verdict"] for i in FIX["items"] if i["id"] == "sensational"), "evidence": "sufficient"}
    a = newsfeed.build(c, v, "Boston, MA", "Massachusetts", NOW, "gemini")
    assert a["important"] is False and a["important_reason"] is None


def test_social_and_self_published_posts_are_not_shown():
    v = {"pet_related": True, "category": "health_research", "geography": "national", "significance": "low",
         "evidence": "sufficient"}
    assert newsfeed.accept(v, "city", "medium.com") == "social_post"
    assert newsfeed.accept({**v, "category": "community_event", "geography": "local"}, "city", "facebook.com") \
        == "social_post"
    assert newsfeed.accept(v, "city", "avma.org") is None and newsfeed.accept(v, "city", "msn.com") is None


def test_at_most_three_important_updates_and_none_when_nothing_qualifies():
    arts = [{"important": True, "section": "updates", "category": "policy", "species": [], "score": i} for i in range(5)]
    s = newsfeed.sections(arts)
    assert len(s["important"]) == 3 and len(s["updates"]) == 2
    assert newsfeed.sections([{**arts[0], "important": False, "section": "local"}])["important"] == []


# ---------------- ranking and personalisation ----------------
def test_recent_local_and_credible_rank_higher():
    v = {"category": "adoption_shelter", "geography": "local", "significance": "normal", "species": [],
         "conditions": [], "place": None, "important_reason": None, "evidence": "sufficient"}
    c = newsfeed.candidate(RAW[0])
    fresh = newsfeed.build(c, v, "Boston, MA", "Massachusetts", NOW, "gemini")
    old = newsfeed.build(c, v, "Boston, MA", "Massachusetts", NOW + timedelta(days=30), "gemini")
    far = newsfeed.build(c, {**v, "geography": "state"}, "Boston, MA", "Massachusetts", NOW, "gemini")
    anon = newsfeed.build({**c, "domain": "example-blog.net"}, v, "Boston, MA", "Massachusetts", NOW, "gemini")
    assert fresh["score"] > old["score"] and fresh["score"] > far["score"] and fresh["score"] > anon["score"]
    assert fresh["geo_label"] == "Boston, MA" and far["geo_label"] == "Massachusetts"


def test_pet_conditions_and_species_rerank_and_label(gemini):
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    ckd_cat = newsfeed.pet_profile("cat", ["FCKD"], {"FCKD": "chronic kidney disease"})
    ranked = newsfeed.personalize(feed["articles"], ckd_cat)
    research = next(a for a in ranked if "kidney disease progression" in a["title"])
    assert research["relevance_label"] == "Relevant to chronic kidney disease"
    assert ranked[0] is research or ranked[0]["relevance_label"] == "Relevant to chronic kidney disease"
    plain = newsfeed.personalize(feed["articles"], None)
    assert next(a for a in plain if "kidney disease progression" in a["title"])["relevance_label"] \
        == "Peer-reviewed feline kidney disease study"
    assert all("relevance_label" not in a for a in feed["articles"])          # the cached copy is untouched


def test_scope_accepts_the_new_names_and_old_radius_values():
    assert [newsfeed.scope_of(r) for r in (5, 10, 25, 50)] == ["near", "city", "state", "state"]
    assert newsfeed.scope_of(25, "near") == "near" and newsfeed.scope_of(10, "bogus") == "city"


# ---------------- fallbacks ----------------
def test_classifier_down_uses_a_short_conservative_keyword_feed(gemini):
    gemini.mode = "down"
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    ids = shown_ids(feed)
    assert feed["classified_by"] == "rules" and feed["counts"]["accepted"] <= newsfeed.RULE_LIMIT
    assert ids <= {"local_adoption", "local_clinic", "ma_policy", "fda_recall"}
    for junk in ("bakery", "sports_ambiguous", "wrong_region", "social_post", "injection", "sensational"):
        assert junk not in ids
    assert not any(a["important"] for a in feed["articles"])


@pytest.mark.parametrize("mode", ["garbage", "bad_values"])
def test_malformed_model_answers_are_never_trusted(gemini, mode):
    gemini.mode = mode
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    if mode == "garbage":           # the batch failed as a whole: the keyword fallback, never every headline
        assert feed["classified_by"] == "rules"
    else:                           # answers arrived but none fit the schema: nothing is shown on their word
        assert feed["articles"] == [] and feed["counts"]["reasons"]["unclassified"] == len(RAW) - 4


def test_no_model_configured_runs_the_keyword_fallback(monkeypatch):
    monkeypatch.setattr(newsfeed.llm, "available", lambda: False)
    feed = newsfeed.run(RAW, PLACE, "city", now=NOW)
    assert feed["classified_by"] == "rules" and "bakery" not in shown_ids(feed)


# ---------------- the endpoint: cache, isolation, availability ----------------
class FakeDB:
    def __init__(self, row=None):
        self.row, self.writes = row, []

    def __call__(self, sql, params=(), one=False):
        s = sql.lstrip()
        if s.startswith("INSERT"):
            self.writes.append(params)
            self.row = {"items": json.loads(params[2]), "fetched_at": datetime.now(timezone.utc)}
            return None
        if "FROM newsletter_cache" in s:
            return self.row
        if "FROM pets" in s:
            return {"p_mimi": {"species": "cat", "conditions": [{"code": "FCKD", "name": "CKD"}]},
                    "p_rex": {"species": "dog", "conditions": []}}[params[0]]
        return None if one else []


@pytest.fixture
def endpoint(monkeypatch, gemini, caregivers):
    db = FakeDB()
    monkeypatch.setattr(misc, "q", db)
    monkeypatch.setattr(misc, "J", lambda x: json.dumps(x))
    monkeypatch.setattr(misc, "_fetch_news", lambda z, s: (PLACE, [dict(r) for r in RAW]))
    db.lock_free = True

    @contextmanager
    def lock(zip_code, radius):
        yield db.lock_free
    monkeypatch.setattr(misc, "_refresh_lock", lock)
    monkeypatch.setattr(newsfeed, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    caregivers.roles[("p_rex", "u_rita")] = "owner"
    return db


RITA = {"user_id": "u_rita", "display_name": "Rita", "zip_code": "02115"}


def test_endpoint_returns_sections_and_caches_one_generic_feed(endpoint):
    r = misc.newsletter(zip="02115", scope="city", user=RITA)
    assert r["area"] == "Boston, MA" and r["scope_label"] == "City & nearby" and r["status"] == "ok"
    assert len(r["important"]) == 3 and r["items"][:3] == r["important"]
    assert all(a["section"] == "local" for a in r["local"]) and r["counts"]["accepted"] == len(r["items"])
    assert "domain" not in r["items"][0] and "score" not in r["items"][0]
    assert len(endpoint.writes) == 1 and endpoint.writes[0][:2] == ("02115", 10)


def test_personal_ranking_never_reaches_the_shared_cache(endpoint):
    cat = misc.newsletter(zip="02115", scope="city", pet_id="p_mimi", user=RITA)
    dog = misc.newsletter(zip="02115", scope="city", pet_id="p_rex", user=RITA)
    assert len(endpoint.writes) == 1                                  # the second request used the cache
    stored = endpoint.writes[0][2]
    for leak in ("relevance_label", "p_mimi", "p_rex", "u_rita", "Relevant to"):
        assert leak not in stored
    label = {a["title"]: a["relevance_label"] for a in cat["items"]}
    assert "Relevant to chronic kidney disease" in label.values()
    assert "Relevant to chronic kidney disease" not in {a["relevance_label"] for a in dog["items"]}


def test_a_pet_the_caller_does_not_care_for_is_refused(endpoint):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        misc.newsletter(zip="02115", pet_id="p_someone_else", user=RITA)
    assert e.value.status_code == 404


def test_old_cache_rows_of_unscreened_headlines_are_ignored(endpoint):
    endpoint.row = {"items": [{"title": "Dead cat bounce lifts stocks"}], "fetched_at": datetime.now(timezone.utc)}
    r = misc.newsletter(zip="02115", user=RITA)
    assert r["cached"] is False and all("Dead cat" not in a["title"] for a in r["items"])


def test_classifier_outage_prefers_the_earlier_classified_feed(endpoint, gemini):
    misc.newsletter(zip="02115", user=RITA)
    endpoint.row["fetched_at"] -= timedelta(hours=7)                 # expired
    gemini.mode = "down"
    r = misc.newsletter(zip="02115", user=RITA)
    assert r["stale"] is True and r["classified_by"] == "gemini" and len(r["important"]) == 3


def test_unavailable_sources_differ_from_no_relevant_news(endpoint, monkeypatch, gemini):
    monkeypatch.setattr(misc, "_fetch_news", lambda z, s: (PLACE, []))
    down = misc.newsletter(zip="02115", user=RITA)
    assert down["status"] == "unavailable" and down["items"] == [] and endpoint.writes == []
    junk = [r for r in RAW if "bakery" in r["title"] or "Bruins" in r["title"]]
    monkeypatch.setattr(misc, "_fetch_news", lambda z, s: (PLACE, [dict(r) for r in junk]))
    quiet = misc.newsletter(zip="02115", user=RITA)
    assert quiet["status"] == "ok" and quiet["items"] == []


def test_bad_zip_is_422_and_unknown_zip_404(endpoint, monkeypatch):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        misc.newsletter(zip="0211x", user=RITA)
    assert e.value.status_code == 422

    def unknown(z, s):
        raise misc.ZipNotFound(z)
    monkeypatch.setattr(misc, "_fetch_news", unknown)
    with pytest.raises(HTTPException) as e:
        misc.newsletter(zip="00000", user=RITA)
    assert e.value.status_code == 404


def test_provider_errors_are_not_shown_to_visitors(endpoint, monkeypatch):
    def boom(z, s):
        raise RuntimeError("401 Unauthorized: token for projects/secret-project expired")
    monkeypatch.setattr(misc, "_fetch_news", boom)
    r = misc.newsletter(zip="02115", user=RITA)
    assert r["status"] == "unavailable" and "secret-project" not in json.dumps(r)


# ---------------- important updates for the selected pet ----------------
def _imp(title, category, species, conditions, score):
    return {"title": title, "category": category, "species": species, "conditions": conditions, "important": True,
            "important_reason": title, "section": "updates", "score": score}


def test_important_updates_follow_the_pet_but_keep_urgent_alerts():
    arts = [_imp("research A", "health_research", ["cat"], [], 3.0),
            _imp("research B", "health_research", ["dog"], [], 2.9),
            _imp("policy", "policy", [], [], 2.8),
            _imp("kidney study", "health_research", ["cat"], ["kidney disease"], 1.0),
            _imp("pet food recall", "recall", ["all_pets"], [], 0.5),
            _imp("dog food recall", "recall", ["dog"], [], 2.95)]
    cat = newsfeed.pet_profile("cat", ["FCKD"], {"FCKD": "chronic kidney disease"})
    top = [a["title"] for a in newsfeed.sections(newsfeed.personalize(arts, cat), cat)["important"]]
    assert top == ["pet food recall", "kidney study", "research A"]      # urgent, then its condition, then score
    rest = newsfeed.sections(newsfeed.personalize(arts, cat), cat)["updates"]
    assert {"dog food recall", "research B"} <= {a["title"] for a in rest}  # other species: ordinary feed only
    plain = [a["title"] for a in newsfeed.sections(newsfeed.personalize(arts, None))["important"]]
    assert plain == ["dog food recall", "pet food recall", "research A"]  # no pet: urgent first, then score


# ---------------- freshness, stale limit, single flight ----------------
def test_response_says_when_the_feed_was_updated(endpoint):
    r = misc.newsletter(zip="02115", user=RITA)
    assert r["updated_at"] and datetime.fromisoformat(r["updated_at"]) > datetime.now(timezone.utc) - timedelta(minutes=1)
    again = misc.newsletter(zip="02115", user=RITA)
    assert again["cached"] is True and again["updated_at"] == endpoint.row["fetched_at"].isoformat()


@pytest.mark.parametrize("hours, shown", [(10, True), (misc.NEWS_STALE_MAX_H + 2, False)])
def test_an_expired_feed_stands_in_only_for_a_limited_time(endpoint, monkeypatch, hours, shown):
    misc.newsletter(zip="02115", user=RITA)
    endpoint.row["fetched_at"] -= timedelta(hours=hours)
    monkeypatch.setattr(misc, "_fetch_news", lambda z, s: (PLACE, []))           # every source down
    r = misc.newsletter(zip="02115", user=RITA)
    assert (r["stale"], r["status"]) == ((True, "ok") if shown else (False, "unavailable"))
    assert bool(r["items"]) is shown


def test_articles_past_the_age_limit_are_dropped_from_a_cached_feed(endpoint):
    misc.newsletter(zip="02115", user=RITA)
    old = (datetime.now(timezone.utc) - timedelta(days=newsfeed.MAX_AGE_DAYS + 1)).isoformat()
    for a in endpoint.row["items"]["articles"][:2]:
        a["published"] = old
    r = misc.newsletter(zip="02115", user=RITA)
    assert len(r["items"]) == len(endpoint.row["items"]["articles"]) - 2


def test_a_request_that_finds_the_feed_being_built_waits_instead_of_classifying(endpoint, gemini, monkeypatch):
    endpoint.lock_free = False                      # another request holds the lock for this ZIP and area
    built = {"v": newsfeed.CACHE_VERSION, "status": "ok", "area": "Boston, MA", "articles": [], "counts": {},
             "classified_by": "gemini"}

    def other_request_finishes(_s):
        endpoint.row = {"items": built, "fetched_at": datetime.now(timezone.utc)}
    monkeypatch.setattr(misc.time, "sleep", other_request_finishes)
    r = misc.newsletter(zip="02115", user=RITA)
    assert r["status"] == "ok" and r["cached"] is True and gemini.prompts == [] and endpoint.writes == []


def test_waiting_gives_up_after_a_bounded_time(endpoint, gemini, monkeypatch):
    endpoint.lock_free = False
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(misc.time, "time", lambda: next(clock))
    monkeypatch.setattr(misc.time, "sleep", lambda s: None)
    r = misc.newsletter(zip="02115", user=RITA)
    assert r["status"] == "unavailable" and gemini.prompts == []
