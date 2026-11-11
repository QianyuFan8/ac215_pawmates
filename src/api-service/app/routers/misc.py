"""Profile, visit report, Ask (RAG proxy), groups, newsletter."""
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote_plus

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from .. import config, llm, obs, report, storage
from ..auth import id_token_headers
from ..db import J, q

router = APIRouter(prefix="/api")


# ---------------- profile ----------------
@router.get("/me", tags=["profile"])
def me():
    u = q("SELECT * FROM users WHERE user_id=%s", (config.DEMO_USER_ID,), one=True)
    p = q("SELECT * FROM pets WHERE pet_id=%s", (config.DEMO_PET_ID,), one=True)
    b = q("SELECT * FROM baseline_measurements WHERE pet_id=%s ORDER BY measured_on", (config.DEMO_PET_ID,))
    # what this deployment can actually do, so the UI offers only what works
    caps = {"voice": config.STT_BACKEND != "none", "llm": llm.available()}
    return {"user": u, "pet": p, "baselines": b, "capabilities": caps}


# ---------------- visit report ----------------
class ReportIn(BaseModel):
    start: date
    end: date


@router.post("/reports", tags=["report"])
def make_report(body: ReportIn):
    t0 = time.time()
    r = report.build(config.DEMO_PET_ID, body.start, body.end)
    obs.event("report", latency_ms=int((time.time() - t0) * 1000), days=(body.end - body.start).days + 1)
    return r


@router.get("/reports/{report_id}.pdf", tags=["report"])
def report_pdf(report_id: str):
    r = q("""SELECT r.pdf_bucket, r.pdf_key, r.period_start, r.period_end, p.name
             FROM reports r JOIN pets p USING (pet_id) WHERE r.report_id=%s""", (report_id,), one=True)
    if not r:
        raise HTTPException(404, "no such report")
    # the file ends up in a vet's inbox or a downloads folder, so name it for a human, not for the database
    pet = re.sub(r"[^A-Za-z0-9]+", "-", r["name"]).strip("-") or "pet"
    filename = f"{pet}-visit-report-{r['period_start']:%Y-%m-%d}-to-{r['period_end']:%Y-%m-%d}.pdf"
    return Response(storage.get_bytes(r["pdf_bucket"], r["pdf_key"]), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------------- Ask BetterPaws (RAG) ----------------
class AskIn(BaseModel):
    question: str


@router.post("/ask", tags=["ask"])
def ask(body: AskIn):
    t0 = time.time()
    try:
        r = httpx.post(f"{config.RAG_URL}/answer", json={"question": body.question, "species": "cat"},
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
              citations=len(a.get("citations", [])), scope=a.get("scope"))
    q("""INSERT INTO chat_turns(user_id, question, answer, citations, sufficient, latency_ms)
         VALUES (%s,%s,%s,%s,%s,%s)""", (config.DEMO_USER_ID, body.question, a["answer"], J(a.get("citations", [])),
                                         a.get("sufficient"), int((time.time() - t0) * 1000)))
    return a


# ---------------- groups ----------------
@router.get("/groups", tags=["groups"])
def groups(search: str = ""):
    return q("""SELECT g.*, EXISTS(SELECT 1 FROM group_members m WHERE m.group_id=g.group_id AND m.is_self) AS joined,
                (SELECT count(*) FROM group_members m WHERE m.group_id=g.group_id) AS members
                FROM groups g WHERE g.name ILIKE %s OR g.description ILIKE %s OR %s = ANY(g.tags)
                ORDER BY g.name""", (f"%{search}%", f"%{search}%", search.lower()))


@router.get("/groups/recommended", tags=["groups"])
def recommended(k: int = 3):
    """Rule-based: Jaccard overlap between group tags and the pet's profile tags; species must match."""
    pet = q("SELECT * FROM pets WHERE pet_id=%s", (config.DEMO_PET_ID,), one=True)
    user = q("SELECT * FROM users WHERE user_id=%s", (config.DEMO_USER_ID,), one=True)
    tags = set(user.get("interests") or [])
    for c in pet["conditions"]:
        if "kidney" in c["name"]:
            tags |= {"ckd", "kidney", "renal_diet", "subq_fluids"}
    if pet["birth_date"] and (date.today() - pet["birth_date"]).days > 365 * 10:
        tags.add("senior")
    rows = q("""SELECT g.*, EXISTS(SELECT 1 FROM group_members m WHERE m.group_id=g.group_id AND m.is_self) AS joined
                FROM groups g WHERE g.species IS NULL OR g.species=%s""", (pet["species"],))
    scored = []
    for g in rows:
        gt = set(g["tags"])
        s = len(gt & tags) / len(gt | tags) if gt | tags else 0
        if s > 0 and not g["joined"]:
            scored.append({**g, "score": round(s, 2), "why": sorted(gt & tags)})
    return sorted(scored, key=lambda x: -x["score"])[:k]


@router.post("/groups/{group_id}/join", tags=["groups"])
def join(group_id: str):
    u = q("SELECT display_name FROM users WHERE user_id=%s", (config.DEMO_USER_ID,), one=True)
    q("INSERT INTO group_members(group_id, member_name, is_self) VALUES (%s,%s,true) ON CONFLICT DO NOTHING",
      (group_id, u["display_name"]))
    return {"ok": True}


@router.post("/groups/{group_id}/leave", tags=["groups"])
def leave(group_id: str):
    q("DELETE FROM group_members WHERE group_id=%s AND is_self", (group_id,))
    return {"ok": True}


@router.get("/groups/{group_id}/messages", tags=["groups"])
def group_messages(group_id: str, limit: int = 50, before_id: int | None = None):
    return q("""SELECT * FROM group_messages WHERE group_id=%s AND NOT reported AND (%s::bigint IS NULL OR id < %s)
                ORDER BY id DESC LIMIT %s""", (group_id, before_id, before_id, limit))


class Post(BaseModel):
    body: str


@router.post("/groups/{group_id}/messages", tags=["groups"])
def post_group(group_id: str, p: Post):
    u = q("SELECT display_name FROM users WHERE user_id=%s", (config.DEMO_USER_ID,), one=True)
    return q("INSERT INTO group_messages(group_id, author, body) VALUES (%s,%s,%s) RETURNING *",
             (group_id, u["display_name"], p.body[:2000]), one=True)


@router.post("/groups/messages/{msg_id}/report", tags=["groups"])
def report_msg(msg_id: int):
    q("UPDATE group_messages SET reported=true WHERE id=%s", (msg_id,))
    return {"ok": True}


# ---------------- newsletter ----------------
NEWS_TIMEOUT_S = 5        # per request
NEWS_BUDGET_S = 18        # total, so a slow network cannot hang the Newsletter tab
NEWS_TOPICS = ("pet adoption event", "animal shelter", "cats")


def news_scope(radius: int) -> str:
    return "town only" if radius <= 5 else "town and surroundings" if radius <= 10 else "town and the whole state"


def news_queries(city: str, state_abbr: str, state_name: str, radius: int) -> list[str]:
    """Google News RSS searches by keyword only: it does not know where an article happened, so a distance
    cannot be measured. The radius widens the search area instead:
      <= 5 mi   the town's name must appear ("Boston" in quotes)
      <= 10 mi  town + state, unquoted (Google also returns nearby places)
      >  10 mi  the same, plus state-wide searches"""
    if radius <= 5:
        return [f'{t} "{city}" {state_abbr}' for t in NEWS_TOPICS]
    queries = [f"{t} {city} {state_abbr}" for t in NEWS_TOPICS]
    if radius > 10:
        queries += [f"{t} {state_name}" for t in NEWS_TOPICS[:2]]
    return queries


def merge_news(per_query: list[list[dict]], limit: int = 30) -> list[dict]:
    """Take results from each search in turn (1st of each, then 2nd of each, ...), dropping repeated titles,
    so every search contributes before the cap - otherwise the first search alone fills all 30 slots."""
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


def _fetch_news(zip_code: str, radius: int) -> list[dict]:
    deadline = time.time() + NEWS_BUDGET_S
    z = httpx.get(f"https://api.zippopotam.us/us/{zip_code}", timeout=NEWS_TIMEOUT_S).json()
    place = z["places"][0]
    city, state = place["place name"], place["state abbreviation"]
    per_query = []
    for query in news_queries(city, state, place["state"], radius):
        if time.time() > deadline:        # keep whatever we already have
            break
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}+when:30d&hl=en-US&gl=US&ceid=US:en"
        r = None
        try:
            r = httpx.get(url, timeout=NEWS_TIMEOUT_S, follow_redirects=True)
            root = ET.fromstring(r.text)
        except Exception as e:            # one bad feed must not lose the others; but say why (seen on Cloud Run)
            obs.event("news_feed_failed", logging.WARNING, query=query, error=f"{type(e).__name__}: {str(e)[:150]}",
                      status=r.status_code if r is not None else None,
                      final_url=str(r.url)[:120] if r is not None else None)
            continue
        per_query.append([{"title": it.findtext("title"), "link": it.findtext("link"),
                           "published": it.findtext("pubDate"), "source": it.findtext("source"),
                           "query": query, "area": f"{city}, {state}"} for it in root.iter("item")])
    return merge_news(per_query)


@router.get("/newsletter", tags=["newsletter"])
def newsletter(zip: str | None = None, radius: int = 10):
    zip_code = zip or q("SELECT zip_code FROM users WHERE user_id=%s", (config.DEMO_USER_ID,), one=True)["zip_code"]
    c = q("SELECT * FROM newsletter_cache WHERE zip_code=%s AND radius_mi=%s", (zip_code, radius), one=True)
    if c and c["fetched_at"] > datetime.now(timezone.utc) - timedelta(hours=6):
        return {"zip": zip_code, "radius": radius, "scope": news_scope(radius), "cached": True, "items": c["items"]}
    try:
        items = _fetch_news(zip_code, radius)
    except Exception as e:  # offline / API down -> fallback file
        import json, os
        fp = os.path.join(config.DATA_DIR, "newsletter_fallback.json")
        items = json.load(open(fp)) if os.path.exists(fp) else []
        return {"zip": zip_code, "radius": radius, "scope": news_scope(radius), "cached": False, "fallback": True,
                "error": str(e), "items": items}
    obs.event("newsletter", zip=zip_code, radius=radius, items=len(items))
    if items:   # never cache an empty result for 6 hours: it is usually a failed fetch, not a quiet news month
        q("""INSERT INTO newsletter_cache(zip_code, radius_mi, items) VALUES (%s,%s,%s)
             ON CONFLICT (zip_code, radius_mi) DO UPDATE SET items=EXCLUDED.items, fetched_at=now()""",
          (zip_code, radius, J(items)))
    return {"zip": zip_code, "radius": radius, "scope": news_scope(radius), "cached": False, "items": items}
