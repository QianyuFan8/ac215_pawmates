"""Resolve informal time expressions against the message submission time.

Returns (start, end, certainty, matched_text). Certainty follows the DB enum:
exact | approx | part_of_day | window | day | ambiguous
"""
import re
from datetime import datetime, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
PARTS = {  # part of day -> (start_hour, end_hour)
    "early morning": (5, 7), "morning": (6, 11), "before breakfast": (6, 7.5), "breakfast": (7, 8),
    "afternoon": (12, 17), "evening": (18, 22), "dinner": (18, 19.5), "night": (19, 23.99),
}
NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
       "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "tenth": 10, "fifteenth": 15,
       "twentieth": 20, "twenty-first": 21, "thirtieth": 30}


def _at(day: datetime, h: float) -> datetime:
    return day.replace(hour=int(h), minute=int(round((h % 1) * 60)) % 60, second=0, microsecond=0)


def _part(text: str):
    if "breakfast" in text and "dinner" in text:
        return None  # spans the whole day
    for k in ["before breakfast", "early morning", "breakfast", "dinner", "morning", "afternoon", "evening", "night"]:
        if k in text:
            return k
    return None


def _clock(text: str, part: str | None):
    m = re.search(r"\b(?:around|about|at|like)\s+(\d{1,2}|" + "|".join(NUM) + r")(?::(\d\d))?\s*(am|pm|a\.m\.|p\.m\.)?(?!\s*(?:bowls?|pounds?|lbs?|times|cups?|ml|mils|milli\w*|of|big|small|clumps?|days?)\b)", text)
    if not m:
        return None
    h = int(m.group(1)) if m.group(1).isdigit() else NUM[m.group(1)]
    mins = int(m.group(2) or 0)
    ap = (m.group(3) or "").replace(".", "")
    if ap == "pm" or (not ap and part in ("evening", "dinner", "night", "afternoon") and h < 12):
        h = h + 12 if h < 12 else h
    return h + mins / 60


def _label(parts):
    out = []
    for p in " ".join(x for x in parts if x).split():
        if p not in out:
            out.append(p)
    return " ".join(out)


def resolve(text: str, ref: datetime, default_day_only: bool = True):
    t = text.lower()
    part = _part(t)
    day = None
    matched = []

    if "the other day" in t or "a few days ago" in t or "recently" in t:
        s = _at(ref - timedelta(days=3), 0)
        e = _at(ref - timedelta(days=1), 23.99)
        return s, e, "ambiguous", "the other day"
    if re.search(r"\blast night\b|\blast night's\b", t):
        day, part = ref - timedelta(days=1), part if part in ("dinner",) else "night"
        matched.append("last night")
    elif "yesterday" in t:
        day = ref - timedelta(days=1)
        matched.append("yesterday")
    elif re.search(r"\b(this morning|this evening|this afternoon|tonight|today)\b", t):
        day = ref
        matched.append(re.search(r"\b(this morning|this evening|this afternoon|tonight|today)\b", t).group(1))
        if "tonight" in t:
            part = "night"
    else:
        hits = [(m.start(), wd) for wd in WEEKDAYS for m in re.finditer(rf"\b{wd}\b", t)]
        if hits:
            _, wd = min(hits)  # first weekday mentioned wins
            back = (ref.weekday() - WEEKDAYS.index(wd)) % 7
            cand = ref - timedelta(days=back)
            ph = PARTS.get(part or "morning", (0, 0))
            if _at(cand, ph[0]) > ref:  # that part of today hasn't happened yet -> last week
                cand -= timedelta(days=7)
            day = cand
            matched.append(wd)

    if day is None and part:  # "at breakfast" with no day -> most recent such meal
        day = ref if _at(ref, PARTS[part][0]) <= ref else ref - timedelta(days=1)
    if day is None:
        return None
    clock = _clock(t, part)
    if clock is not None:
        return _at(day, clock), None, "approx", _label(matched + [part])
    if part:
        a, b = PARTS[part]
        if part in ("breakfast", "dinner"):
            return _at(day, a + (b - a) / 2), None, "part_of_day", _label(matched + [part])
        return _at(day, a), _at(day, b), ("window" if "before" in part else "part_of_day"), _label(matched + [part])
    return _at(day, 0), _at(day, 23.99), "day", _label(matched)


def resolve_since(text: str, ref: datetime):
    """'since the twentieth' / 'since Monday' / 'this week' -> start datetime."""
    t = text.lower()
    m = re.search(r"since (?:the )?(\d{1,2})(?:st|nd|rd|th)?\b", t) or re.search(r"since (?:the )?([a-z\-]+)", t)
    if m:
        g = m.group(1)
        d = int(g) if g.isdigit() else ORD.get(g)
        if d:
            cand = ref.replace(day=d, hour=0, minute=0, second=0, microsecond=0) if d <= 28 or ref.day >= d else None
            if cand is None or cand > ref:
                prev_month_end = ref.replace(day=1) - timedelta(days=1)
                cand = prev_month_end.replace(day=d, hour=0, minute=0, second=0, microsecond=0)
            return cand
        if g in WEEKDAYS:
            back = (ref.weekday() - WEEKDAYS.index(g)) % 7 or 7
            return _at(ref - timedelta(days=back), 0)
    if "this week" in t:
        return _at(ref - timedelta(days=ref.weekday()), 0)
    if "this month" in t:
        return _at(ref.replace(day=1), 0)
    return _at(ref - timedelta(days=14), 0)


def when_text(start, end, certainty, tz=None) -> str:
    """Absolute, report-friendly time: 'Mon Sep 21, ~8 PM' / 'Tue Sep 22, 6:00-7:30 AM' / 'Tue Sep 29'."""
    s = start if isinstance(start, datetime) else datetime.fromisoformat(str(start))
    e = None if end is None else (end if isinstance(end, datetime) else datetime.fromisoformat(str(end)))
    if tz:
        s = s.astimezone(tz); e = e.astimezone(tz) if e else None
    day = f"{s:%a %b} {s.day}"
    hm = lambda d: (f"{d:%I}".lstrip("0") + (f":{d:%M}" if d.minute else ""))
    if certainty == "day" or (e and e - s >= timedelta(hours=23)):
        return day
    if certainty in ("exact", "approx") or not e:
        return f"{day}, {'~' if certainty != 'exact' else ''}{hm(s)} {s:%p}"
    if e.date() != s.date():
        return f"{day} {hm(s)} {s:%p} - {e:%a} {hm(e)} {e:%p}"
    return f"{day}, {hm(s)}{'' if s.strftime('%p') == e.strftime('%p') else ' ' + s.strftime('%p')}-{hm(e)} {e:%p}"
