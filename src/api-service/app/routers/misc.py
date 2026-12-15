"""User-level features (not tied to one pet): Ask (RAG proxy), support groups, newsletter."""
import io
import logging
import re
import secrets
import time
import xml.etree.ElementTree as ET
import zlib
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from .. import conditions, config, db, demo, llm, newsfeed, obs
from ..access import active, check, current_user
from ..auth import id_token_headers
from ..db import J, q

router = APIRouter(prefix="/api")
Me = Depends(current_user)


# ---------------- Ask BetterPaws (RAG) ----------------
# Turns are grouped into conversations so the app can list past chats and reopen one. Each question is still
# answered on its own by bp-rag: the conversation is for the user, not context for the model.
class AskIn(BaseModel):
    question: str
    conversation_id: str | None = None      # None starts a new conversation with this question
    pet_id: str | None = None               # the pet selected in the app: its record personalises the answer


ASK_OBSERVATIONS = 15    # the latest confirmed events sent with a question (bp-rag accepts at most 20)


def _age_years(birth: date | None, today: date) -> int | None:
    if not birth:
        return None
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def pet_context(pet_id: str) -> dict | None:
    """What bp-rag may know about the pet: its profile, the vet's care plan and the latest confirmed events.
    Only the pet's own record - no caregiver names, messages or other pets. The caller has checked access."""
    from ..report import _fmt_attrs
    pet = q("SELECT name, species, breed, sex, birth_date, conditions, care_plan FROM pets WHERE pet_id=%s",
            (pet_id,), one=True)
    if not pet:
        return None
    today = datetime.now(config.TZ).date()
    rows = q("""SELECT event_type, occurred_start, attributes FROM events
                WHERE pet_id=%s AND status='confirmed' ORDER BY occurred_start DESC NULLS LAST LIMIT %s""",
             (pet_id, ASK_OBSERVATIONS))
    total = q("SELECT count(*) AS n FROM events WHERE pet_id=%s AND status='confirmed'", (pet_id,), one=True)["n"]
    conds = [(c.get("name") or c.get("code") or "") + (f" ({c['stage_note']})" if c.get("stage_note") else "")
             for c in (pet.get("conditions") or []) if isinstance(c, dict)]
    return {"name": pet["name"][:60], "species": (pet.get("species") or "cat")[:20],
            "breed": (pet.get("breed") or None) and pet["breed"][:80], "sex": (pet.get("sex") or None) and pet["sex"][:40],
            "age_years": _age_years(pet.get("birth_date"), today),
            "conditions": [c[:200] for c in conds if c][:12],
            "care_plan": [str(x)[:200] for x in (pet.get("care_plan") or []) if x][:20],
            "observations": [{"date": r["occurred_start"].astimezone(config.TZ).date().isoformat() if r["occurred_start"] else "",
                              "type": r["event_type"][:40], "detail": _fmt_attrs(r["event_type"], r["attributes"] or {})[:300]}
                             for r in rows],
            "observations_total": total, "today": today.isoformat()}


def _own_conversation(conversation_id: str, user: dict) -> None:
    """404 for a conversation that does not exist or is someone else's (the same answer, so ids cannot be probed)."""
    if not q("SELECT 1 FROM conversations WHERE conversation_id=%s AND user_id=%s",
             (conversation_id, user["user_id"]), one=True):
        raise HTTPException(404, "Conversation not found.")


@router.post("/ask", tags=["ask"])
def ask(body: AskIn, user: dict = Me):
    if body.conversation_id:
        _own_conversation(body.conversation_id, user)      # before bp-rag, so a bad id costs nothing
    payload = {"question": body.question, "species": "cat"}
    if body.pet_id:
        check(body.pet_id, user, "viewer")                  # 404 for a pet this user cannot see, before bp-rag
        pet = pet_context(body.pet_id)
        if pet:
            payload["pet"] = pet
    t0 = time.time()
    try:
        r = httpx.post(f"{config.RAG_URL}/answer", json=payload,
                       headers=id_token_headers(config.RAG_URL), timeout=config.RAG_TIMEOUT_S)
        r.raise_for_status()
    except httpx.TimeoutException:
        obs.event("ask", logging.ERROR, outcome="timeout", latency_ms=int((time.time() - t0) * 1000))
        raise HTTPException(504, "The care library did not answer in time. Please try again.")
    except httpx.HTTPError as e:
        obs.event("ask", logging.ERROR, outcome="unavailable", error=type(e).__name__,
                  latency_ms=int((time.time() - t0) * 1000))
        raise HTTPException(503, f"The care library is unavailable: {type(e).__name__}")
    a = r.json()
    # end-to-end Ask latency as the user sees it (bp-rag logs its own stage timings as event rag_answer)
    obs.event("ask", outcome="ok" if a.get("sufficient") else "not_found", latency_ms=int((time.time() - t0) * 1000),
              rag_ms=(a.get("timings") or {}).get("total_ms"), generator=a.get("generator"),
              citations=len(a.get("citations", [])), scope=a.get("scope"), personalized=bool(a.get("personalized")))
    # One statement, so it is atomic: create the conversation (or bump the existing one) and log the turn in it.
    # Written only after a successful answer, so a failed question never leaves an empty conversation behind.
    cid = body.conversation_id or "c_" + secrets.token_hex(8)
    q("""WITH c AS (
             INSERT INTO conversations(conversation_id, user_id, title) VALUES (%s,%s,%s)
             ON CONFLICT (conversation_id) DO UPDATE SET updated_at=now()
             WHERE conversations.user_id=EXCLUDED.user_id
             RETURNING conversation_id)
         INSERT INTO chat_turns(conversation_id, user_id, question, answer, citations, sufficient, latency_ms)
         SELECT conversation_id, %s,%s,%s,%s,%s,%s FROM c""",
      (cid, user["user_id"], body.question.strip()[:60] or "Question",
       user["user_id"], body.question, a["answer"], J(a.get("citations", [])), a.get("sufficient"),
       int((time.time() - t0) * 1000)))
    return {**a, "conversation_id": cid}


@router.get("/conversations", tags=["ask"])
def conversations(limit: int = Query(30, ge=1, le=100), before: datetime | None = None, user: dict = Me):
    """The caller's conversations, most recently used first. Page with `before` = the last row's updated_at."""
    return q("""SELECT c.conversation_id, c.title, c.created_at, c.updated_at,
                (SELECT count(*) FROM chat_turns t WHERE t.conversation_id=c.conversation_id) AS turns
                FROM conversations c
                WHERE c.user_id=%s AND (%s::timestamptz IS NULL OR c.updated_at < %s)
                ORDER BY c.updated_at DESC LIMIT %s""", (user["user_id"], before, before, limit))


@router.get("/conversations/{conversation_id}/turns", tags=["ask"])
def conversation_turns(conversation_id: str, limit: int = Query(20, ge=1, le=100), before: int | None = None,
                       user: dict = Me):
    """The latest `limit` turns, oldest first, ready to render top to bottom. Older ones: `before` = the first turn_id."""
    _own_conversation(conversation_id, user)
    rows = q("""SELECT turn_id, question, answer, citations, sufficient, created_at FROM chat_turns
                WHERE conversation_id=%s AND (%s::bigint IS NULL OR turn_id < %s)
                ORDER BY turn_id DESC LIMIT %s""", (conversation_id, before, before, limit))
    return list(reversed(rows))


@router.delete("/conversations/{conversation_id}", tags=["ask"])
def delete_conversation(conversation_id: str, user: dict = Me):
    """Deletes the conversation and, by cascade, its turns."""
    if not q("DELETE FROM conversations WHERE conversation_id=%s AND user_id=%s RETURNING conversation_id",
             (conversation_id, user["user_id"]), one=True):
        raise HTTPException(404, "Conversation not found.")
    return {"deleted": conversation_id}


# ---------------- groups ----------------
JOINED = "EXISTS(SELECT 1 FROM group_members m WHERE m.group_id=g.group_id AND m.user_id=%s) AS joined"


@router.get("/groups", tags=["groups"])
def groups(search: str = "", user: dict = Me):
    return q(f"""SELECT g.*, {JOINED},
                (SELECT count(*) FROM group_members m WHERE m.group_id=g.group_id) AS members
                FROM groups g WHERE g.name ILIKE %s OR g.description ILIKE %s OR %s = ANY(g.tags)
                ORDER BY g.name""", (user["user_id"], f"%{search}%", f"%{search}%", search.lower()))


def user_tags(user: dict, pets: list[dict]) -> set[str]:
    """What a caregiver might want a group for: their interests + every pet they care for (its condition packs'
    group_tags, and `senior` past 10 years)."""
    tags = set(user.get("interests") or [])
    for p in pets:
        tags |= conditions.group_tags(p["conditions"])
        if p["birth_date"] and (date.today() - p["birth_date"]).days > 365 * 10:
            tags.add("senior")
    return tags


@router.get("/groups/recommended", tags=["groups"])
def recommended(k: int = 3, user: dict = Me):
    """Rule-based: Jaccard overlap between group tags and the tags of the user and all pets they care for;
    a group for one species is offered only if one of those pets is that species."""
    pets = q(f"""SELECT p.pet_id, p.species, p.conditions, p.birth_date FROM pet_caregivers c JOIN pets p USING (pet_id)
                 WHERE c.user_id=%s AND {active('c')}""", (user["user_id"],))
    pets = demo.scoped_pets(user, pets)
    tags = user_tags(user, pets)
    species = sorted({p["species"] for p in pets})
    rows = q(f"""SELECT g.*, {JOINED} FROM groups g WHERE g.species IS NULL OR g.species = ANY(%s)""",
             (user["user_id"], species))
    scored = []
    for g in rows:
        gt = set(g["tags"])
        s = len(gt & tags) / len(gt | tags) if gt | tags else 0
        if s > 0 and not g["joined"]:
            scored.append({**g, "score": round(s, 2), "why": sorted(gt & tags)})
    return sorted(scored, key=lambda x: -x["score"])[:k]


@router.post("/groups/{group_id}/join", tags=["groups"])
def join(group_id: str, user: dict = Me):
    if not q("SELECT 1 FROM groups WHERE group_id=%s", (group_id,), one=True):
        raise HTTPException(404, "no such group")
    q("""INSERT INTO group_members(group_id, user_id, member_name) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",
      (group_id, user["user_id"], user["display_name"]))
    return {"ok": True}


@router.post("/groups/{group_id}/leave", tags=["groups"])
def leave(group_id: str, user: dict = Me):
    q("DELETE FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, user["user_id"]))
    return {"ok": True}


def _group(group_id: str) -> None:
    if not q("SELECT 1 FROM groups WHERE group_id=%s", (group_id,), one=True):
        raise HTTPException(404, "no such group")


# Groups are open communities: every signed-in caregiver can list them and preview a discussion before joining,
# so reading needs a session (never anonymous), posting needs membership, and reporting needs a session and a
# message the caller can read.
@router.get("/groups/{group_id}/messages", tags=["groups"])
def group_messages(group_id: str, limit: int = Query(50, ge=1, le=100), before_id: int | None = None,
                   user: dict = Me):
    _group(group_id)
    return q("""SELECT * FROM group_messages WHERE group_id=%s AND NOT reported AND (%s::bigint IS NULL OR id < %s)
                ORDER BY id DESC LIMIT %s""", (group_id, before_id, before_id, limit))


class Post(BaseModel):
    body: str


@router.post("/groups/{group_id}/messages", tags=["groups"])
def post_group(group_id: str, p: Post, user: dict = Me):
    if not q("SELECT 1 FROM group_members WHERE group_id=%s AND user_id=%s", (group_id, user["user_id"]), one=True):
        raise HTTPException(403, "join the group to post")
    if not p.body.strip():
        raise HTTPException(422, "Write a message before sending.")
    return q("INSERT INTO group_messages(group_id, author, author_id, body) VALUES (%s,%s,%s,%s) RETURNING *",
             (group_id, user["display_name"], user["user_id"], p.body[:2000]), one=True)


@router.post("/groups/messages/{msg_id}/report", tags=["groups"])
def report_msg(msg_id: int, user: dict = Me):
    """Hide a message for review. Any signed-in caregiver who can read the group may report; reporting a message
    that does not exist (or is already hidden) is a 404, so ids cannot be probed silently."""
    if not q("UPDATE group_messages SET reported=true WHERE id=%s AND NOT reported RETURNING id", (msg_id,), one=True):
        raise HTTPException(404, "message not found")
    obs.event("group_message_reported", group_message=msg_id, by=user["user_id"])
    return {"ok": True}


# ---------------- newsletter (Pet Care News) ----------------
# Retrieval only: which searches to run and how to read the feeds. Choosing what to show (clean-up,
# Gemini classification, ranking, the no-model fallback) is app/newsfeed.py.
NEWS_TIMEOUT_S = 5        # per request
NEWS_BUDGET_S = 18        # all feeds together, so a slow network cannot hang the Newsletter tab
NEWS_PER_QUERY = 15       # items kept from each search
NEWS_WORKERS = 4
# Searches about the requested area: the place is added to each (see news_queries)
LOCAL_TOPICS = ("animal shelter OR pet adoption",
                "pet event OR adoption event OR dog park",
                "veterinarian OR animal hospital OR animal control",
                "pet ordinance OR dog license OR animal welfare law")
# Searches that matter wherever they happen: no place is added, the classifier decides the scope
NATIONAL_TOPICS = ("pet food recall OR cat food recall OR dog food recall",
                   "pet medication recall OR FDA veterinary drug approval",
                   "veterinary research study cats OR dogs",
                   "bird flu cats OR pet disease outbreak")


def news_queries(city: str, state_abbr: str, state_name: str, scope: str) -> list[tuple[str, str]]:
    """(search, kind) pairs. News feeds search by keyword only and cannot measure distance, so the scope widens
    the place words instead:  near = the town's name in quotes,  city = town + state (nearby places match too),
    state = the state's name. A place in the search does not make a result local: the classifier checks."""
    place = {"near": f'"{city}" {state_abbr}', "city": f"{city} {state_abbr}"}.get(scope, state_name)
    return [(f"{t} {place}", "local") for t in LOCAL_TOPICS] + [(t, "national") for t in NATIONAL_TOPICS]


def merge_news(per_query: list[list[dict]], limit: int = 30) -> list[dict]:
    """Take results from each search in turn (1st of each, then 2nd of each, ...), dropping repeated titles,
    so every search contributes before the cap - otherwise the first search alone fills every slot."""
    seen, out = set(), []
    for rank in range(max((len(x) for x in per_query), default=0)):
        for results in per_query:
            if rank < len(results):
                it = results[rank]
                key = (it["title"] or "").split(" - ")[0].lower()   # same story from another outlet
                if key not in seen:
                    seen.add(key)
                    out.append(it)
    return out[:limit]


# ---- publisher logos ----
# Google News RSS carries no article image (its links open a Google page whose og:image is the Google News logo),
# so a news card shows the publisher's logo instead. The server fetches it - the browser never calls a third
# party - and only ever from one fixed host, so the domain a client names cannot point the server anywhere else.
LOGO_SOURCE = "https://www.google.com/s2/favicons?sz=128&domain={}"
LOGO_MIN_PX = 32                      # smaller is a blurry favicon: the app shows its topic icon instead
LOGO_TTL_S, LOGO_MISS_TTL_S, LOGO_CACHE_MAX = 7 * 86400, 86400, 500
_DOMAIN = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_logos: dict[str, tuple[float, bytes | None, str]] = {}     # domain -> (expires, image or None, content type)


def news_domain(url: str | None) -> str | None:
    """https://www.cbsnews.com -> cbsnews.com; None for anything that is not a plain public host name."""
    host = (urlparse(url or "").hostname or "").lower().removeprefix("www.")
    return host if _DOMAIN.match(host) else None


def _fetch_logo(domain: str) -> tuple[bytes | None, str]:
    try:
        r = httpx.get(LOGO_SOURCE.format(domain), timeout=NEWS_TIMEOUT_S, follow_redirects=True)
        if r.status_code != 200 or not r.content:
            return None, ""
        with Image.open(io.BytesIO(r.content)) as im:
            if min(im.size) < LOGO_MIN_PX:
                return None, ""
        return r.content, r.headers.get("content-type", "image/png").split(";")[0]
    except Exception as e:                # an unreachable logo is a topic icon in the app, never an error
        obs.event("news_logo_failed", logging.INFO, domain=domain, error=f"{type(e).__name__}: {str(e)[:120]}")
        return None, ""


def _google_items(root, query: str, kind: str = "local") -> list[dict]:
    rows = []
    for it in list(root.iter("item"))[:NEWS_PER_QUERY]:
        src = it.find("source")
        domain = news_domain(src.get("url") if src is not None else None)
        rows.append({"title": it.findtext("title"), "link": it.findtext("link"), "published": it.findtext("pubDate"),
                     "source": it.findtext("source"), "description": it.findtext("description"), "domain": domain,
                     "logo": f"/api/newsletter/logo?domain={domain}" if domain else None,
                     "via": "google", "query": query, "kind": kind})
    return rows


# ---- Bing News: the fallback source ----
# Google News RSS rate-limits by IP: from Cloud Run its feeds sometimes time out or answer 429 for hours (seen
# 2026-12-12, every query of every ZIP). Bing's news RSS (public, no key) then answers the same searches. Its links
# are click-tracking URLs with the article's address in `url=`, so the card links to the article itself and gets the
# outlet's logo from that domain. Bing items also name a picture, but it is not reliably the article's (one of two
# checked was an unrelated skincare ad), so it is not shown.
BING_NEWS = "https://www.bing.com/news/search?q={}&format=rss"


def _child(it, name: str):
    """Bing namespaces its extra fields with the feed's own URL: match on the local name."""
    return next((ch.text for ch in it if ch.tag == name or ch.tag.endswith("}" + name)), None)


def _bing_article(link: str | None) -> str | None:
    """The article's own address from Bing's click URL (url=...), or None when there is none."""
    u = (parse_qs(urlparse(link or "").query).get("url") or [None])[0]
    return u if u and urlparse(u).scheme in ("http", "https") and urlparse(u).hostname else None


def _bing_items(root, query: str, kind: str = "local") -> list[dict]:
    rows = []
    for it in list(root.iter("item"))[:NEWS_PER_QUERY]:
        article = _bing_article(it.findtext("link"))
        domain = news_domain(article)
        rows.append({"title": it.findtext("title"), "link": article or it.findtext("link"), "published": it.findtext("pubDate"),
                     "source": _child(it, "Source"), "description": it.findtext("description"), "domain": domain,
                     "logo": f"/api/newsletter/logo?domain={domain}" if domain else None,
                     "via": "bing", "query": query, "kind": kind})
    return rows


def _feed(url: str, query: str):
    """One RSS feed parsed, or None (logged) when it times out, is refused or is not RSS."""
    r = None
    try:
        r = httpx.get(url, timeout=NEWS_TIMEOUT_S, follow_redirects=True)
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}")
        return ET.fromstring(r.text)
    except Exception as e:                # say why (seen on Cloud Run: ReadTimeout, 429, a consent page)
        obs.event("news_feed_failed", logging.WARNING, query=query, host=urlparse(url).hostname,
                  error=f"{type(e).__name__}: {str(e)[:150]}", status=r.status_code if r is not None else None,
                  final_url=str(r.url)[:120] if r is not None else None)
        return None


class ZipNotFound(Exception):
    pass


def news_place(zip_code: str) -> dict:
    """ZIP -> {"city", "state", "state_name"} (zippopotam.us). ZipNotFound for an unknown ZIP."""
    r = httpx.get(f"https://api.zippopotam.us/us/{zip_code}", timeout=NEWS_TIMEOUT_S)
    if r.status_code == 404:
        raise ZipNotFound(zip_code)
    p = r.json()["places"][0]
    return {"city": p["place name"], "state": p["state abbreviation"], "state_name": p["state"]}


def _run_feeds(url_of, reader, queries: list[tuple[str, str]], deadline: float) -> list[list[dict]]:
    """Every search in parallel (bounded), each answer read by `reader`; a search that fails or is late is skipped."""
    def one(qk):
        query, kind = qk
        if time.time() > deadline:
            return []
        root = _feed(url_of(query), query)
        return reader(root, query, kind) if root is not None else []
    with ThreadPoolExecutor(max_workers=NEWS_WORKERS) as pool:
        return list(pool.map(one, queries))


def _google_url(query: str) -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(query)}+when:30d&hl=en-US&gl=US&ceid=US:en"


def _fetch_news(zip_code: str, scope: str = "city") -> tuple[dict, list[dict]]:
    """(place, raw feed items). Google News first; when its first search fails (it rate-limits by IP, and every
    other search would wait out the same timeout) Bing News answers the same searches."""
    deadline = time.time() + NEWS_BUDGET_S
    place = news_place(zip_code)
    queries = news_queries(place["city"], place["state"], place["state_name"], scope)
    first = _feed(_google_url(queries[0][0]), queries[0][0])
    if first is not None:
        per_query = [_google_items(first, *queries[0])] + _run_feeds(_google_url, _google_items, queries[1:], deadline)
    else:
        per_query = _run_feeds(lambda q_: BING_NEWS.format(quote_plus(q_)), _bing_items, queries, deadline)
        obs.event("news_fallback", source="bing", items=sum(len(x) for x in per_query))
    return place, merge_news(per_query, limit=len(queries) * NEWS_PER_QUERY)


# ---- the Newsletter's locate button: a point -> its ZIP code ----
# The browser asks the person for their location; the server turns it into a ZIP with the US Census geocoder
# (public, no key). The point is rounded to 0.01 degree (about 1 km) before it leaves the server, and it is
# neither stored nor logged: only the ZIP goes back to the page, which then loads the news for it.
GEO_URL = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
GEO_LAYER = "2020 Census ZIP Code Tabulation Areas"


@router.get("/geo/zip", tags=["newsletter"])
def zip_for_location(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180), user: dict = Me):
    """The ZIP code (Census ZCTA) around a point, rounded to about 1 km first. 404 outside the US ZIP areas."""
    lat, lon = round(lat, 2), round(lon, 2)
    try:
        r = httpx.get(GEO_URL, timeout=8, params={"x": lon, "y": lat, "benchmark": "Public_AR_Current",
                                                  "vintage": "Current_Current", "layers": GEO_LAYER, "format": "json"})
        r.raise_for_status()
        areas = r.json()["result"]["geographies"].get(GEO_LAYER) or []
    except Exception as e:
        obs.event("geo_zip_failed", logging.WARNING, error=f"{type(e).__name__}: {str(e)[:120]}")   # no coordinates
        raise HTTPException(502, "Location lookup is not available right now. Enter a ZIP code.")
    if not areas or not areas[0].get("ZCTA5"):
        raise HTTPException(404, "No US ZIP code was found at your location. Enter a ZIP code.")
    return {"zip": areas[0]["ZCTA5"]}


@router.get("/newsletter/logo", tags=["newsletter"])
def news_logo(domain: str, user: dict = Me):
    """A news publisher's logo (at least 32 px), fetched once and kept in memory; 404 when there is none."""
    d = domain.lower().removeprefix("www.")
    if not _DOMAIN.match(d):
        raise HTTPException(422, "not a domain name")
    now = time.time()
    hit = _logos.get(d)
    if not hit or hit[0] < now:
        data, ctype = _fetch_logo(d)
        if len(_logos) >= LOGO_CACHE_MAX:
            _logos.pop(next(iter(_logos)))
        hit = _logos[d] = (now + (LOGO_TTL_S if data else LOGO_MISS_TTL_S), data, ctype)
    _, data, ctype = hit
    if not data:
        return Response(status_code=404, headers={"Cache-Control": "private, max-age=86400"})
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=604800"})


NEWS_TTL_H = {"gemini": 6, "mixed": 2, "rules": 1}     # a model-classified feed is kept longest
NEWS_STALE_MAX_H = 48     # an expired feed may stand in while sources are down, but never for longer than this
NEWS_WAIT_S = 30          # how long a request waits for another one that is already building the same feed


def _news_profile(pet_id: str | None, user: dict) -> dict | None:
    """The selected pet's species and condition topics for ranking (the caller must care for the pet)."""
    if not pet_id:
        return None
    check(pet_id, user)
    pet = q("SELECT species, conditions FROM pets WHERE pet_id=%s", (pet_id,), one=True) or {}
    codes = conditions.codes_of(pet.get("conditions"))
    names = {c: (conditions.packs().get(c) or {}).get("condition") for c in codes}
    return newsfeed.pet_profile(pet.get("species"), codes, {c: n for c, n in names.items() if n})


def _cached_feed(zip_code: str, radius: int) -> tuple[dict | None, datetime | None]:
    """The cached feed when it was built by this version of the pipeline. Older rows (plain lists of unfiltered
    headlines) are ignored, so they can never reach the page."""
    c = q("SELECT * FROM newsletter_cache WHERE zip_code=%s AND radius_mi=%s", (zip_code, radius), one=True)
    if c and isinstance(c["items"], dict) and c["items"].get("v") == newsfeed.CACHE_VERSION:
        return c["items"], c["fetched_at"]
    return None, None


def _fresh(feed: dict | None, at: datetime | None) -> bool:
    return bool(feed) and at > datetime.now(timezone.utc) - timedelta(hours=NEWS_TTL_H.get(feed.get("classified_by"), 1))


def _usable_stale(feed: dict | None, at: datetime | None) -> bool:
    return bool(feed) and at > datetime.now(timezone.utc) - timedelta(hours=NEWS_STALE_MAX_H)


@contextmanager
def _refresh_lock(zip_code: str, radius: int):
    """Single flight across requests and API replicas: a Postgres advisory lock per ZIP and area, so concurrent
    cold requests classify once. Yields True for the request that holds it."""
    key = zlib.crc32(f"newsletter:{zip_code}:{radius}".encode())
    with db.pool().connection() as conn:
        got = conn.execute("SELECT pg_try_advisory_lock(%s) AS ok", (key,)).fetchone()["ok"]
        try:
            yield got
        finally:
            if got:
                conn.execute("SELECT pg_advisory_unlock(%s)", (key,))


def _unavailable(scope: str, area: str | None = None) -> dict:
    return {"v": newsfeed.CACHE_VERSION, "status": "unavailable", "area": area, "scope": scope, "articles": [],
            "counts": {}, "classified_by": None}


def news_feed(zip_code: str, scope: str) -> tuple[dict, datetime | None, bool, bool]:
    """(feed, updated_at, cached, stale). Prefers, in order: a fresh cached feed; a new feed; an expired cached
    feed (at most NEWS_STALE_MAX_H old) when the sources or the classifier are unavailable; an "unavailable"
    feed. Never a list of unscreened headlines. Only one request at a time builds a given feed."""
    radius = newsfeed.SCOPES[scope]
    cached, at = _cached_feed(zip_code, radius)
    if _fresh(cached, at):
        return cached, at, True, False
    with _refresh_lock(zip_code, radius) as mine:
        if not mine:                       # another request is building this feed: wait for its result
            deadline = time.time() + NEWS_WAIT_S
            while time.time() < deadline:
                time.sleep(0.5)
                newer, newer_at = _cached_feed(zip_code, radius)
                if newer and (at is None or newer_at > at):
                    return newer, newer_at, True, False
            return (cached, at, True, True) if _usable_stale(cached, at) else (_unavailable(scope), None, False, False)
        cached, at = _cached_feed(zip_code, radius)      # it may have been built while this one waited
        if _fresh(cached, at):
            return cached, at, True, False
        try:
            place, raw = _fetch_news(zip_code, scope)
        except ZipNotFound:
            raise HTTPException(404, "We could not find that ZIP code.")
        except Exception as e:             # the ZIP service is down: nothing can be searched
            obs.event("newsletter_failed", logging.WARNING, zip=zip_code, error=f"{type(e).__name__}: {str(e)[:150]}")
            raw, place = [], None
        if not raw:                        # every feed failed: a recent older feed, or say so
            if _usable_stale(cached, at):
                return cached, at, True, True
            return _unavailable(scope, f"{place['city']}, {place['state']}" if place else None), None, False, False
        feed = newsfeed.run(raw, place, scope)
        obs.event("newsletter", zip=zip_code, scope=scope, by=feed["classified_by"],
                  **{k: v for k, v in feed["counts"].items() if isinstance(v, int)}, **feed.get("usage", {}))
        if feed["classified_by"] == "rules" and llm.available() and _usable_stale(cached, at) \
                and cached.get("classified_by") != "rules":
            return cached, at, True, True  # the classifier failed: its earlier answer beats the keyword fallback
        q("""INSERT INTO newsletter_cache(zip_code, radius_mi, items) VALUES (%s,%s,%s)
             ON CONFLICT (zip_code, radius_mi) DO UPDATE SET items=EXCLUDED.items, fetched_at=now()""",
          (zip_code, radius, J(feed)))
        return feed, datetime.now(timezone.utc), False, False


PUBLIC_FIELDS = ("title", "link", "source", "published", "snippet", "logo", "category", "category_label", "section",
                 "geography", "geo_label", "species", "conditions", "important", "important_reason",
                 "relevance_label", "pet_match", "classified_by")


@router.get("/newsletter", tags=["newsletter"])
def newsletter(zip: str | None = None, radius: int = 10, scope: str | None = None, pet_id: str | None = None,
               user: dict = Me):
    """Pet Care News for a ZIP code: important updates, health & policy updates, local news and events.
    `scope` is near / city / state (older clients send radius 5 / 10 / 25). `pet_id`, when given, ranks the
    feed for that pet (species, conditions); it is applied after the shared cache and never stored."""
    zip_code = zip or user.get("zip_code") or "02115"
    if not re.fullmatch(r"\d{5}", zip_code):
        raise HTTPException(422, "Enter a 5-digit ZIP code.")
    sc = newsfeed.scope_of(radius, scope)
    profile = _news_profile(pet_id, user)
    feed, updated_at, cached, stale = news_feed(zip_code, sc)
    cutoff = datetime.now(timezone.utc) - timedelta(days=newsfeed.MAX_AGE_DAYS)     # a stale feed ages too
    current = [a for a in feed["articles"] if (d := newsfeed.parse_date(a.get("published"))) is None or d >= cutoff]
    parts = newsfeed.sections(newsfeed.personalize(current, profile), profile)
    parts = {k: [{f: a.get(f) for f in PUBLIC_FIELDS} for a in v] for k, v in parts.items()}
    counts = feed.get("counts") or {}
    return {"zip": zip_code, "scope": sc, "scope_label": newsfeed.SCOPE_LABELS[sc], "radius": newsfeed.SCOPES[sc],
            "area": feed.get("area"), "status": feed.get("status", "ok"), "cached": cached, "stale": stale,
            "updated_at": updated_at.isoformat() if updated_at else None, "classified_by": feed.get("classified_by"),
            "counts": {k: counts[k] for k in ("candidates", "accepted", "rejected") if k in counts},
            **parts, "items": parts["important"] + parts["updates"] + parts["local"]}
