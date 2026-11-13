"""Step 3A: transcript -> candidate events + discourse cues.

Two implementations with the same output shape:
  * extract_llm   - OpenAI-compatible JSON-mode call (used when LLM_API_KEY is set)
  * extract_rules - regex baseline, deterministic, no network (fallback + evaluation baseline)

Output:
{
  "is_question": bool,
  "query": {"event_type", "intent", "since"} | None,
  "cues": {"correction", "hearsay", "different", "maybe_logged", "additional", "reporter"},
  "candidates": [{"event_type", "occurred_start", "occurred_end", "time_certainty",
                  "time_text", "attributes", "quote"}]
}
"""
import json
import logging
import re
from datetime import datetime

from .. import conditions as packs
from .. import llm, obs
from . import timeparse

# The keyword fallback's patterns come from the pet's condition packs (app/conditions, "keywords" + "priority").
# For a CKD pet they are exactly the original patterns, in the original order.


def _patterns(conditions=None, care_plan=None) -> list[tuple[str, str]]:
    pats = [(t["type"], t["keywords"]) for t in packs.event_types(conditions) if t.get("keywords")]
    terms = care_plan_terms(care_plan)
    # A derived term that another event type already claims belongs to that type, not to `medication`:
    # "bloodwork (creatinine, SDMA)" in a care plan would otherwise make every creatinine note a medication
    # as well as a lab_result, because both patterns would match and each match opens its own span.
    others = [kw for t, kw in pats if t != "medication"]
    terms = [x for x in terms if not any(re.search(o, x) for o in others)]
    if not terms:
        return pats
    extra = "|".join(sorted(terms))
    return [(t, (kw if t != "medication" else f"(?:{kw}|{extra})")) for t, kw in pats]


# A caregiver writes "the gel", "lactulose at six", "his Solensia shot" - never "medication" or "dose", which
# is all the shared `medication` keywords know. Every one of those words is already in the pet's
# care_plan_from_vet (pets.care_plan in the database), so the vocabulary is read from there per pet rather
# than drug names being hardcoded into condition packs shared by every cat with that condition.
DOSE_FORMS = ("gel", "drops?", "liquid", "injections?", "shots?", "supplements?", "tablets?", "capsules?",
              "pills?", "syrup", "paste", "ointment", "patch(?:es)?", "chews?")
# Generic drug names end in a small set of stems; brand names (Solensia) are caught by their dose form.
DRUG_SUFFIX = re.compile(r"\w{4,}(ole|ine|ide|ose|mab|pril|statin|azole|idone|nib|tin)$", re.I)


def care_plan_terms(care_plan) -> list[str]:
    """This pet's medication words as regex fragments; empty when the care plan names none."""
    if not care_plan:
        return []
    terms: set[str] = set()
    for line in care_plan if isinstance(care_plan, list) else [str(care_plan)]:
        for tok in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", str(line)):
            low = tok.lower()
            if DRUG_SUFFIX.fullmatch(low) and low not in CARE_PLAN_STOP:
                terms.add(low)
        for form in DOSE_FORMS:
            if re.search(rf"\b{form}\b", str(line), re.I):
                terms.add(form)
                # the plan's wording and the caregiver's differ: "pain injection once a month" in the plan,
                # "his Solensia shot today" in the note
                terms.update(DOSE_SYNONYMS.get(form, ()))
    return sorted(terms)


DOSE_SYNONYMS = {"injections?": ("shots?",), "shots?": ("injections?",),
                 "tablets?": ("pills?",), "pills?": ("tablets?",), "capsules?": ("pills?",)}


# words that look like a generic drug name but are plain English in a care plan
CARE_PLAN_STOP = {"medicine", "routine", "baseline", "decline", "online", "wet", "dose", "glucose", "close",
                  "advise", "increase", "decrease", "anytime", "mealtime", "bedtime", "daytime"}


WORDNUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
           "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
           "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
           "ninety": 90, "hundred": 100,
           "a": 1, "once": 1, "twice": 2}

# "sixty milliliters", "a hundred and fifty mils", "twenty-five ml" - a caregiver dictating a volume says the
# number, and the previous list held only fifty / one hundred / two hundred, so every other amount was lost.
_INT_WORD = "|".join(sorted((w for w, v in WORDNUM.items() if w not in ("a", "once", "twice")),
                            key=len, reverse=True))
SPOKEN_INT = re.compile(rf"\b((?:\d+|{_INT_WORD})(?:[-\s]+(?:and\s+)?(?:\d+|{_INT_WORD}))*)\b", re.I)


def _spoken_int(phrase: str):
    """'a hundred and fifty' -> 150, 'twenty-five' -> 25, '60' -> 60. None if it is not a number."""
    parts = [p for p in re.split(r"[-\s]+|\band\b", phrase.lower()) if p and p != "and"]
    total = run = 0
    for tok in parts:
        v = float(tok) if re.fullmatch(r"\d+(\.\d+)?", tok) else WORDNUM.get(tok)
        if v is None:
            return None
        if v == 100:
            run = (run or 1) * 100
            total += run
            run = 0
        else:
            run += v
    return int(total + run)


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


def _types(sentence: str, patterns: list[tuple[str, str]]):
    s = sentence.lower()
    found = [t for t, pat in patterns if re.search(pat, s)]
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
        "maybe_logged": bool(re.search(r"not sure if i logged|already logged|logged this|i told you|that (foamy|same)"
                                       r"|" + SELF_CHECK, t)),
        "additional": bool(re.search(ADDITIONAL, t)),
    }


# "another forty milliliters", "the rest of her fluids": a further amount *given*, which is a second
# administration and never a contradiction of the first. Deliberately requires an amount with a unit --
# a bare "another one" is how people describe one more vomit inside the same episode, where the two
# reports really do contradict each other on the count.
_NUMW = "|".join(sorted((w for w in WORDNUM if w not in ("a", "once", "twice")), key=len, reverse=True))
ADDITIONAL = (rf"\b(?:another|a second|an extra|a further)\s+(?:about\s+|roughly\s+)?"
              rf"(?:\d+|{_NUMW})(?:[-\s]+(?:and\s+)?(?:\d+|{_NUMW}))*\s*"
              r"(?:ml\b|milliliters?|mils\b|cc\b|mg\b|milligrams?|pills?|tablets?|drops?|units?)"
              r"|\btopped (?:it|her|him) up\b|\bthe rest of (?:the|her|his)\b|\bfinish(?:ed|ing)? the rest\b")


# "Did I already tell you about ...?" is a caregiver checking whether something is recorded, not a question
# about the history. It is phrased as a question and must still be reconciled as a report.
SELF_CHECK = (r"did i (?:already )?(?:tell|mention|log|say)|already (?:told|mentioned|logged)"
              r"|is that (?:in there|logged|recorded)|making sure (?:that'?s|it'?s) in")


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
        m = re.search(SPOKEN_INT.pattern + r"\s*(?:ml|milliliters?|mils|cc)\b", t, re.I)
        if m:
            v = _spoken_int(m.group(1))
            if v is not None:
                a["volume_ml"] = v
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


def extract_rules(transcript: str, submitted_at: datetime, reply_mode: bool = False, conditions=None,
                  care_plan=None) -> dict:
    text = transcript.strip()
    pats = _patterns(conditions, care_plan)
    c = cues(text)
    # A note is a question only when it is actually punctuated as one. Matching on the opening word alone
    # threw away any note that began with a question word -- "Did Pepper's evening gel at eight thirty. She
    # squirmed a bit but I got it on." is a care action, and the whole note (both sentences) was discarded.
    # The mark may be on any sentence: "How many since Monday? Filling in the vet form." is still a question.
    is_q = any(sn.endswith("?") for sn in _sentences(text))
    if is_q and re.search(SELF_CHECK, text.lower()):
        is_q = False                      # a duplicate check, not a question about the history
    if is_q:
        types = _types(text, pats)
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
        ts = _types(s, pats)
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


SYSTEM = """You extract structured pet-health observations from a caregiver's voice note about a pet with a chronic condition.
Return JSON: {"is_question": bool, "query": null | {"event_type": str|null, "intent": "count_and_last"|"lookup", "since": ISO8601},
"cues": {"correction": bool, "hearsay": bool, "reporter": "self"|"partner"|..., "different": bool, "maybe_logged": bool,
         "additional": bool},   # additional: a further amount was GIVEN ("another 40 ml"), a second administration
"candidates": [{"event_type": one of the TYPES below,
  "occurred_start": ISO8601 with offset, "occurred_end": ISO8601|null,
  "time_certainty": one of [exact, approx, part_of_day, window, day, ambiguous],
  "time_text": the words that gave the time, "attributes": {...}, "quote": exact span from the transcript}]}
Rules: resolve relative times ("last night", "Tuesday morning") against SUBMITTED_AT. If the day cannot be determined ("the other day") use time_certainty "ambiguous" with a window.
Only include attributes that are stated, using the attribute keys listed for each type. Anything that fits no type is
"other", with attributes {label: a short name for it, description}. Never diagnose. A sentence that only references an
earlier event (e.g. "different from Monday's") is not a new candidate.
TYPES (event_type: attribute keys):
{types}"""


def extract_llm(transcript: str, submitted_at: datetime, reply_mode: bool = False, conditions=None,
                care_plan=None) -> dict:
    user = json.dumps({"SUBMITTED_AT": submitted_at.isoformat(), "REPLY_TO_CLARIFICATION": reply_mode,
                       "CARE_PLAN": care_plan or [], "TRANSCRIPT": transcript})
    data, meta = llm.chat_json(SYSTEM.replace("{types}", packs.prompt_types(conditions)), user)
    data.setdefault("candidates", [])
    data.setdefault("cues", cues(transcript))
    data["_meta"] = meta
    return data


def extract(transcript: str, submitted_at: datetime, reply_mode: bool = False, conditions=None,
            care_plan=None) -> dict:
    """conditions: the pet's conditions (pets.conditions); they choose the event types (app/conditions).
    care_plan: the pet's care_plan_from_vet lines (pets.care_plan); they name this pet's medication."""
    if llm.available():
        try:
            return extract_llm(transcript, submitted_at, reply_mode, conditions, care_plan)
        except Exception as e:  # network / parse failure -> deterministic fallback
            obs.event("llm_fallback", logging.WARNING, component="extract", error=f"{type(e).__name__}: {str(e)[:200]}")
            res = extract_rules(transcript, submitted_at, reply_mode, conditions, care_plan)
            res["_fallback_reason"] = str(e)
            return res
    return extract_rules(transcript, submitted_at, reply_mode, conditions, care_plan)
