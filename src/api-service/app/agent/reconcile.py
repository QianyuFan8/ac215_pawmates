"""Step 5A: decide how a candidate relates to confirmed history.

Pure function (no DB) so it can be unit-tested against data/observations/*/events_gold.jsonl.
decision ∈ new | duplicate | supplement | correction | conflict | clarify

`cues["additional"]` ("another 40 ml", "the rest of her fluids") marks a further amount *given*. For the
event types in ADMINISTERED that makes the candidate a second administration outright, before any
same-episode matching runs.

Several caregivers per pet. A history event may carry `_authors` (PgStore adds it, the offline MemStore does not):
    {"created_by": user_id, "fields": {path: user_id who stated the current value}, "names": {user_id: name}}
With it, and the note's `author`:
  - a correction of a value another caregiver reported is NOT applied: it becomes a conflict for them to settle
    (`assignees`), so nobody silently overwrites someone else's observation;
  - a conflict with another caregiver's value is assigned to them, and the question names both people.
A duplicate from another caregiver stays a duplicate: it corroborates the event (their note is added as evidence).
Without `_authors` (single caregiver, offline evaluation) every decision is exactly as before.
"""
from datetime import datetime, timedelta

WINDOW = timedelta(hours=72)        # history pulled from SQL around the candidate time
SAME_EPISODE = timedelta(hours=2)   # times closer than this (with window slack) = same episode
CORRECTION_SPAN = timedelta(hours=14)
ADDITIVE_TEXT = {"content", "context", "basis"}   # free-text attrs merged, not overwritten
# Care actions a caregiver performs, where the amount is something administered rather than a property of
# one episode: two of them close together are two administrations, and the amounts add up instead of
# disagreeing. A measurement ("three clumps", "9.1 lb") is the opposite - two values for one episode
# contradict each other.
ADMINISTERED = {"fluid_therapy", "medication"}


def _dt(x):
    if x is None:
        return None
    return x if isinstance(x, datetime) else datetime.fromisoformat(str(x))


def _span(e):
    s = _dt(e.get("occurred_start"))
    en = _dt(e.get("occurred_end")) or s
    return s, en


def _overlap(a, b, slack=timedelta(0)):
    (as_, ae), (bs, be) = _span(a), _span(b)
    if not as_ or not bs:
        return False
    return as_ - slack <= be and bs - slack <= ae


def _whole_days(a, b):
    return a.get("time_certainty") == "day" and b.get("time_certainty") == "day"


def _distance(a, b):
    (as_, ae), (bs, be) = _span(a), _span(b)
    ma, mb = as_ + (ae - as_) / 2, bs + (be - bs) / 2
    return abs(ma - mb)


def _attr_diff(cand_attrs: dict, ev_attrs: dict):
    added, changed = {}, {}
    for k, v in cand_attrs.items():
        if k not in ev_attrs or ev_attrs[k] in (None, ""):
            added[k] = v
        elif k in ADDITIVE_TEXT:
            old_parts = [p.strip() for p in str(ev_attrs[k]).split(";")]
            new_parts = [p.strip() for p in str(v).split(";") if p.strip() and not any(p.strip() in o or o in p.strip() for o in old_parts)]
            if new_parts:
                added[k] = "; ".join(old_parts + new_parts)
        elif k == "stated_previous":
            continue
        elif ev_attrs[k] != v:
            changed[k] = [ev_attrs[k], v]
    return added, changed


def field_owner(e: dict, path: str) -> str | None:
    """Who reported the current value at `path` (the creator unless a later version changed that field)."""
    a = e.get("_authors") or {}
    return (a.get("fields") or {}).get(path) or a.get("created_by")


def _name(e: dict, uid: str | None, fallback: str = "someone") -> str:
    return ((e.get("_authors") or {}).get("names") or {}).get(uid) or fallback


def decide(cand: dict, history: list[dict], cues: dict, author: str | None = None,
           author_name: str | None = None) -> dict:
    """history: confirmed events of the same pet (any type), dicts with event fields.
    author: user_id of the caregiver whose note this is (None = unknown, single-caregiver behaviour)."""
    d = _decide(cand, history, cues)
    if not author or d["decision"] not in ("correction", "conflict"):
        return d
    e = next(x for x in history if x["event_id"] == d["target_event_id"])
    if not e.get("_authors"):
        return d
    paths = d.get("changes") if d["decision"] == "correction" else d["conflicting_values"]
    # a value that was missing is not anyone's report: filling it in is fine
    others = sorted({field_owner(e, p) for p, (old, _) in paths.items() if old not in (None, "")} - {author, None})
    if not others:
        return d                                    # correcting / contradicting only your own report
    conflicting = {p: v for p, v in paths.items() if v[0] not in (None, "")}
    return {"decision": "conflict", "target_event_id": e["event_id"], "conflicting_values": conflicting,
            "reporter": cues.get("reporter", "self"), "assignees": others,
            "reason": ["corrects_another_caregiver" if d["decision"] == "correction" else "contradicts_another_caregiver"],
            "question": _named_conflict_q(e, conflicting, others, author_name or "this note", cues)}


def _named_conflict_q(e, conflicting, others, author_name, cues):
    path, (old, new) = next(iter(conflicting.items()))
    field = path.split(".")[-1].replace("_", " ").replace("occurred start", "time")
    if path == "occurred_start":
        old, new = f"{_dt(old):%-I:%M %p}", f"{_dt(new):%-I:%M %p}"
    who_old = " and ".join(_name(e, u) for u in others)
    who_new = f"{author_name}'s {cues['reporter']}" if cues.get("hearsay") else author_name
    extra = len([p for p in conflicting if p not in (path, "time_text")])     # time_text travels with occurred_start
    more = f" (and {extra} more detail{'s' if extra > 1 else ''})" if extra else ""
    return (f"{who_old} logged {e['event_type'].replace('_', ' ')} on {_dt(e['occurred_start']):%b %-d} with {field} = {old}; "
            f"{who_new} says {new}{more}. Which is right, or should it be marked uncertain?")


def _decide(cand: dict, history: list[dict], cues: dict) -> dict:
    same = [e for e in history if e["event_type"] == cand["event_type"] and e.get("status", "confirmed") == "confirmed"]

    if cand.get("time_certainty") == "ambiguous":
        near = [e for e in same if _overlap(cand, e, slack=timedelta(hours=24))]
        q = "Which day did this happen"
        if near:
            e = near[0]
            q += f", and is it the same {e['event_type']} you logged for {_dt(e['occurred_start']):%a %b %-d} or a different one?"
        else:
            q += "?"
        return {"decision": "clarify", "target_event_id": near[0]["event_id"] if near else None,
                "reason": ["ambiguous_time"] + ([f"possible_duplicate_of:{near[0]['event_id']}"] if near else []),
                "question": q}

    if cues.get("correction"):
        pool = [e for e in same if _distance(cand, e) <= CORRECTION_SPAN]
        if pool:
            e = min(pool, key=lambda x: _distance(cand, x))
            added, changed = _attr_diff(cand.get("attributes", {}), e.get("attributes", {}))
            time_changed = _dt(cand.get("occurred_start")) != _dt(e.get("occurred_start"))
            changes = {f"attributes.{k}": v for k, v in changed.items()}
            changes.update({f"attributes.{k}": [e["attributes"].get(k), v] for k, v in added.items()})
            if time_changed:
                changes["occurred_start"] = [str(e.get("occurred_start")), cand.get("occurred_start")]
                changes["time_text"] = [e.get("time_text"), cand.get("time_text")]
            return {"decision": "correction", "target_event_id": e["event_id"], "changes": changes}

    # two whole-day reports ("today", "yesterday") are the same episode only on the same calendar day: with the
    # 2 h slack, yesterday 00:00-23:59 used to touch today 00:00-23:59 and "2 bowls yesterday" merged into today
    # "Ana couldn't finish the fluids, so I gave Bramble another forty milliliters at nine fifteen" is a second
    # session 45 minutes after the first, not an argument about how much the first one was. Without this the
    # 2 h same-episode window pulled the two together and every attribute that differed -- the volume, and
    # "she fought me" vs "she was calm for me" -- was reported to the caregivers as a contradiction.
    if cues.get("additional") and cand["event_type"] in ADMINISTERED:
        return {"decision": "new", "target_event_id": None}

    matches = [e for e in same if _overlap(cand, e, slack=timedelta(0) if _whole_days(cand, e) else SAME_EPISODE)]
    if cues.get("different") and not cues.get("maybe_logged"):
        matches = [e for e in matches if _distance(cand, e) < SAME_EPISODE] if cand.get("time_certainty") in ("exact", "approx") else []
    if not matches:
        return {"decision": "new", "target_event_id": None}

    e = min(matches, key=lambda x: _distance(cand, x))
    added, changed = _attr_diff(cand.get("attributes", {}), e.get("attributes", {}))
    if changed:
        return {"decision": "conflict", "target_event_id": e["event_id"],
                "conflicting_values": {f"attributes.{k}": v for k, v in changed.items()},
                "reporter": cues.get("reporter", "self"),
                "question": _conflict_q(e, changed, cues)}
    if added:
        return {"decision": "supplement", "target_event_id": e["event_id"],
                "changes": {f"attributes.{k}": [e["attributes"].get(k), v] for k, v in added.items()}}
    return {"decision": "duplicate", "target_event_id": e["event_id"]}


def _conflict_q(e, changed, cues):
    k, (old, new) = next(iter(changed.items()))
    who = "your " + cues["reporter"] if cues.get("hearsay") else "this note"
    return (f"On {_dt(e['occurred_start']):%b %-d} you logged {k.replace('_', ' ')} = {old}; {who} says {new}. "
            "Which should I keep, or should I mark it as uncertain?")
