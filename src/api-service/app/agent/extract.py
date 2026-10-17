"""Step 3A: transcript -> candidate events + discourse cues.

Two implementations with the same output shape:
  * extract_llm   - OpenAI-compatible JSON-mode call (used when LLM_API_KEY is set)
  * extract_rules - regex baseline, deterministic, no network (fallback + evaluation baseline)

Output:
{
  "is_question": bool,
  "query": {"event_type", "intent", "since"} | None,
  "cues": {"correction", "hearsay", "different", "maybe_logged", "reporter"},
  "candidates": [{"event_type", "occurred_start", "occurred_end", "time_certainty",
                  "time_text", "attributes", "quote"}]
}
"""
import json
import re
from datetime import datetime

from .. import llm
from . import timeparse

EVENT_PATTERNS = {
    "vomiting": r"\b(threw up|throw(?:ing)? up|vomit\w*|puk\w*)\b",
    "fluid_therapy": r"\b(subcutaneous|sub-?q|fluids)\b",
    "weight": r"\b(weigh\w*|pounds?|lbs?|kilograms?|kg)\b",
    "water_intake": r"\b(drink\w*|drank|water bowl|bowls? of water)\b",
    "urination": r"\b(pee|urin\w*|clumps?|litter)\b",
    "appetite": r"\b(ate|eat(?:ing)?|appetite|finished (?:her|his) (?:whole )?(?:breakfast|dinner|food))\b",
    "stool": r"\b(poop\w*|stool|diarrh\w*|constipat\w*)\b",
    "medication": r"\b(pill|tablet|medication|meds|dose)\b",
    "behavior": r"\b(letharg\w*|hiding|sleep\w* (?:a lot|more))\b",
}
PRIORITY = ["vomiting", "fluid_therapy", "weight", "water_intake", "urination", "appetite", "stool", "medication", "behavior"]

WORDNUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "fifty": 50,
           "a": 1, "once": 1, "twice": 2}


def _num(tok: str):
    tok = tok.lower()
    if re.fullmatch(r"\d+(\.\d+)?", tok):
        return float(tok)
    return WORDNUM.get(tok)


def _spoken_decimal(text: str):
    """'nine point one' -> 9.1 ; '9.1' -> 9.1 ; returns list in order of appearance."""
    out = []
    for m in re.finditer(r"\b(\d+(?:\.\d+)?|[a-z]+) point ([a-z]+|\d)\b|\b(\d+\.\d+|\d+)\b", text):
        if m.group(1):
            a, b = _num(m.group(1)), _num(m.group(2))
            if a is not None and b is not None:
                out.append(a + b / 10)
        elif m.group(3):
            out.append(float(m.group(3)))
    return out


def _sentences(text: str):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def _types(sentence: str):
    s = sentence.lower()
    found = [t for t in PRIORITY if re.search(EVENT_PATTERNS[t], s)]
    if "water_intake" in found and "urination" in found:
        found.remove("urination")
    if "fluid_therapy" in found and "water_intake" in found:
        found.remove("water_intake")
    if "vomiting" in found and "appetite" in found and re.search(r"after dinner|undigested", s):
        found.remove("appetite")
    return found


def cues(text: str) -> dict:
    t = text.lower()
    rep = re.search(r"\bmy (partner|husband|wife|mom|dad|roommate|son|daughter|sister|brother|neighbou?r)\b (says|said|thinks|told)", t)
    return {
        "correction": bool(re.search(r"\bactually\b|\bi meant\b|\bcorrection\b|\bnot (?:\w+ ){0,1}\w+, |\bmore like\b|\bwrong\b", t)),
        "hearsay": bool(rep),
        "reporter": (rep.group(1) if rep else "self"),
        "different": bool(re.search(r"\bdifferent (one|episode|time)\b|\bseparate\b|\banother (one|time)\b|\bagain\b", t)),
        "maybe_logged": bool(re.search(r"not sure if i logged|already logged|logged this|i told you|that (foamy|same)", t)),
    }


def _attrs(event_type: str, text: str) -> dict:
    t = text.lower()
    a: dict = {}
    if event_type == "vomiting":
        cnt = re.search(r"\b(once|twice|(\w+) times)\b", t)
        if cnt:
            a["count"] = int(_num(cnt.group(1)) or _num(cnt.group(2) or "") or 1)
        content = []
        if "undigested" in t or "food" in t and "vomit" not in t.split("food")[0][-20:]:
            if "undigested" in t:
                content.append("undigested food")
        if "foam" in t:
            content.append("white foam" if "white" in t else "foam")
        if "clear liquid" in t or "clear fluid" in t:
            content.append("clear liquid")
        if "hairball" in t:
            content.append("hairball")
        if "bile" in t or "yellow" in t:
            content.append("bile")
        if content:
            a["content"] = "; ".join(content)
        if "small amount" in t or "a little" in t:
            a["amount"] = "small"
        if "after dinner" in t:
            a["context"] = "after dinner"
    elif event_type == "appetite":
        fr = []
        for word, val in [("whole", 1.0), ("all of", 1.0), ("most", 0.8), ("half", 0.5), ("quarter", 0.25), ("barely", 0.1), ("nothing", 0.0)]:
            if re.search(rf"\b{word}\b", t):
                fr.append(val)
        if fr:
            a["fraction_eaten"] = round(sum(fr) / len(fr), 2)
        meals = [m for m in ("breakfast", "dinner", "lunch") if m in t]
        if meals:
            a["meal"] = "+".join(meals)
        if "renal" in t or "kidney diet" in t:
            a["food"] = "renal diet"
        if re.search(r"\bbetter|improv", t):
            a["trend"] = "improved"
        elif a.get("fraction_eaten", 1) < 0.75 or re.search(r"\bonly\b|\bless\b|\bpicky\b", t):
            a["trend"] = "decreased"
    elif event_type == "urination":
        m = re.search(r"\b(\w+) (?:big |large |small )?(?:pee )?clumps\b", t)
        if m and _num(m.group(1)) is not None:
            a["clump_count"] = int(_num(m.group(1)))
        if "big" in t or "large" in t:
            a["clump_size"] = "big"
        if "more than usual" in t or "a lot" in t:
            a["trend"] = "increased"
    elif event_type == "water_intake":
        vals = [_num(m.group(1)) for m in re.finditer(r"\b(\w+) bowls?\b", t) if _num(m.group(1)) is not None]
        if vals:
            a["amount_bowls"] = vals[-1]
        if re.search(r"a lot|more than usual|so much", t):
            a["trend"] = "increased"
        if "refill" in t:
            a["basis"] = re.search(r"refill\w*[^.,]*", t).group(0)
    elif event_type == "fluid_therapy":
        a["route"] = "subcutaneous" if re.search(r"subcutaneous|sub-?q", t) else "unspecified"
        m = re.search(r"\b(\d+|one hundred|a hundred|fifty|two hundred)\s*(ml|milliliters?|mils|cc)\b", t)
        if m:
            v = m.group(1)
            a["volume_ml"] = {"one hundred": 100, "a hundred": 100, "fifty": 50, "two hundred": 200}.get(v, None) or int(v)
        if "calm" in t:
            a["tolerance"] = "calm"
        elif re.search(r"fought|struggl|hiss", t):
            a["tolerance"] = "resisted"
        if "prescri" in t:
            a["prescribed"] = True
    elif event_type == "weight":
        nums = _spoken_decimal(t)
        if nums:
            a["value"] = nums[0]
            a["unit"] = "kg" if re.search(r"\bkg|kilo", t) else "lb"
        if "baby scale" in t or "home scale" in t:
            a["method"] = "home scale"
        if len(nums) > 1:
            a["stated_previous"] = nums[1]
    return a


def extract_rules(transcript: str, submitted_at: datetime, reply_mode: bool = False) -> dict:
    text = transcript.strip()
    c = cues(text)
    is_q = text.endswith("?") or bool(re.match(r"^(how|when|what|did|has|is|was|why)\b", text.lower()))
    if is_q:
        types = _types(text)
        return {"is_question": True, "cues": c, "candidates": [],
                "query": {"event_type": types[0] if types else None,
                          "intent": "count_and_last" if re.search(r"how many|last", text.lower()) else "lookup",
                          "since": timeparse.resolve_since(text, submitted_at).isoformat()}}

    if reply_mode:  # answer to a clarification: only time + attributes, no new event split
        r = timeparse.resolve(text, submitted_at)
        cand = {"event_type": None, "attributes": {}, "quote": text}
        if r:
            cand.update(occurred_start=r[0].isoformat(), occurred_end=r[1].isoformat() if r[1] else None,
                        time_certainty=r[2], time_text=r[3])
        return {"is_question": False, "cues": c, "candidates": [cand], "query": None}

    # group sentences into per-event spans: a sentence without an event keyword attaches to the previous event
    spans: list[tuple[str, list[str]]] = []
    for s in _sentences(text):
        ts = _types(s)
        if ts:
            for t in ts:
                existing = next((sp for sp in spans if sp[0] == t), None)
                if existing:
                    existing[1].append(s)
                else:
                    spans.append((t, [s]))
        elif spans:
            spans[-1][1].append(s)
    msg_time = timeparse.resolve(text, submitted_at)
    out = []
    for etype, sents in spans:
        span_text = " ".join(sents)
        r = timeparse.resolve(span_text, submitted_at) or msg_time
        cand = {"event_type": etype, "attributes": _attrs(etype, span_text), "quote": span_text}
        if etype == "urination" and re.search(r"\bfound\b", span_text.lower()) and r and r[2] != "ambiguous":
            # litter findings cover the period since the box was last checked (assume overnight)
            start = (r[0].replace(hour=21, minute=0) - __import__("datetime").timedelta(days=1))
            r = (start, submitted_at, "window", "found this morning (overnight)")
        if r:
            cand.update(occurred_start=r[0].isoformat(), occurred_end=r[1].isoformat() if r[1] else None,
                        time_certainty=r[2], time_text=r[3])
        else:
            cand.update(occurred_start=submitted_at.isoformat(), occurred_end=None,
                        time_certainty="approx", time_text="(reported time)")
        out.append(cand)
    return {"is_question": False, "cues": c, "candidates": out, "query": None}


SYSTEM = """You extract structured pet-health observations from a caregiver's voice note about a cat with chronic kidney disease.
Return JSON: {"is_question": bool, "query": null | {"event_type": str|null, "intent": "count_and_last"|"lookup", "since": ISO8601},
"cues": {"correction": bool, "hearsay": bool, "reporter": "self"|"partner"|..., "different": bool, "maybe_logged": bool},
"candidates": [{"event_type": one of [vomiting, appetite, urination, water_intake, weight, fluid_therapy, medication, stool, behavior, other],
  "occurred_start": ISO8601 with offset, "occurred_end": ISO8601|null,
  "time_certainty": one of [exact, approx, part_of_day, window, day, ambiguous],
  "time_text": the words that gave the time, "attributes": {...}, "quote": exact span from the transcript}]}
Rules: resolve relative times ("last night", "Tuesday morning") against SUBMITTED_AT. If the day cannot be determined ("the other day") use time_certainty "ambiguous" with a window.
Use attribute keys: vomiting{count, content, amount, context}; appetite{meal, fraction_eaten 0-1, food, trend}; urination{clump_count, clump_size, trend};
water_intake{amount_bowls, trend, basis}; weight{value, unit, method, stated_previous}; fluid_therapy{route, volume_ml, tolerance, prescribed}.
Only include attributes that are stated. Never diagnose. A sentence that only references an earlier event (e.g. "different from Monday's") is not a new candidate."""


def extract_llm(transcript: str, submitted_at: datetime, reply_mode: bool = False) -> dict:
    user = json.dumps({"SUBMITTED_AT": submitted_at.isoformat(), "REPLY_TO_CLARIFICATION": reply_mode,
                       "TRANSCRIPT": transcript})
    data, meta = llm.chat_json(SYSTEM, user)
    data.setdefault("candidates", [])
    data.setdefault("cues", cues(transcript))
    data["_meta"] = meta
    return data


def extract(transcript: str, submitted_at: datetime, reply_mode: bool = False) -> dict:
    if llm.available():
        try:
            return extract_llm(transcript, submitted_at, reply_mode)
        except Exception as e:  # network / parse failure -> deterministic fallback
            res = extract_rules(transcript, submitted_at, reply_mode)
            res["_fallback_reason"] = str(e)
            return res
    return extract_rules(transcript, submitted_at, reply_mode)
