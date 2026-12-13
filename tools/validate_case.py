"""Check an observation case for internal consistency before it is used anywhere.

    python tools/validate_case.py data/observations/<case_id>     # one case
    python tools/validate_case.py --all                           # every case folder

Checks the profile (fields, condition codes known to app/conditions), the messages (ids, order, times inside
the scenario window, replies), the gold spec (decisions, event types and attribute keys allowed by the pet's
packs, targets that exist, query counts that match the timeline) and that the built gold files are current.
Exit code 1 if anything is wrong. Standard library only.
"""
import json
import re
import shutil
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/api-service"))
sys.path.insert(0, str(ROOT / "tools"))
from app import conditions  # noqa: E402
import build_gold  # noqa: E402

CASES = ROOT / "data/observations"
DECISIONS = {"new", "duplicate", "supplement", "correction", "conflict", "clarify", "query"}
CERTAINTY = {"exact", "approx", "part_of_day", "window", "day", "ambiguous"}
RESOLUTIONS = {"mark_uncertain", "use_new", "keep_existing"}
DERIVED = {"compared_to", "change_lb", "change_pct"}   # added by the agent (weight vs the last vet weight)
GOLD_FILES = ("events_gold.jsonl", "timeline_gold.jsonl", "clarifications_gold.jsonl", "queries_gold.jsonl")


def iso(s):
    d = datetime.fromisoformat(s)
    if d.tzinfo is None:
        raise ValueError(f"no UTC offset: {s}")
    return d


def validate(case: Path) -> list[str]:
    errs: list[str] = []
    E = errs.append
    try:
        prof = json.loads((case / "pet_profile.json").read_text())
        msgs = [json.loads(line) for line in (case / "messages.jsonl").read_text().splitlines() if line.strip()]
    except Exception as e:
        return [f"cannot read profile/messages: {e}"]

    # ---- profile
    if prof.get("case_id") != case.name:
        E(f"case_id {prof.get('case_id')!r} != folder name")
    user, pet = prof.get("user", {}), prof.get("pet", {})
    for k in ("user_id", "display_name", "zip_code"):
        if not user.get(k):
            E(f"user.{k} missing")
    # caregivers (optional, several-caregiver cases): user = the owner, each with a role; older cases = the owner only
    carers = prof.get("caregivers") or [{**user, "role": "owner", "relation": "owner"}]
    by_id = {c.get("user_id"): c for c in carers}
    if len(by_id) != len(carers):
        E("caregivers: duplicate user_id")
    owners = [c for c in carers if c.get("role") == "owner"]
    if len(owners) != 1 or owners[0].get("user_id") != user.get("user_id"):
        E("caregivers: exactly one owner, and it must be `user`")
    for c in carers:
        if c.get("role") not in ("owner", "editor", "viewer") or not c.get("display_name"):
            E(f"caregiver {c.get('user_id')}: role must be owner|editor|viewer, display_name required")
        if c.get("valid_until"):
            try:
                iso(c["valid_until"])
            except Exception as e:
                E(f"caregiver {c.get('user_id')}: valid_until {e}")
    if not re.fullmatch(r"\d{5}", str(user.get("zip_code", ""))):
        E("user.zip_code must be a 5-digit US ZIP")
    for k in ("pet_id", "name", "species", "breed", "sex", "birth_date", "conditions", "care_plan_from_vet", "baseline_measurements"):
        if k not in pet:
            E(f"pet.{k} missing")
    known = conditions.packs()
    for c in pet.get("conditions", []):
        if c.get("code") not in known:
            E(f"condition code {c.get('code')!r} has no pack in app/conditions")
        if not c.get("name") or not c.get("diagnosed_on"):
            E(f"condition {c.get('code')}: name and diagnosed_on required")
    types = {t["type"]: t for t in conditions.event_types(pet.get("conditions"))}
    win = prof.get("scenario_window", {})
    try:
        w0, w1 = date.fromisoformat(win["start"]), date.fromisoformat(win["end"])
    except Exception:
        return errs + ["scenario_window.start/end missing or not ISO dates"]
    rr = prof.get("report_request", {})
    if not rr.get("from") or not rr.get("to"):
        E("report_request.from/to missing")

    # ---- messages
    prev, ids = None, []
    for i, m in enumerate(msgs, 1):
        mid = m.get("message_id")
        if mid != f"m{i:02d}":
            E(f"message {i}: id {mid!r}, expected m{i:02d}")
        for k, v in (("case_id", case.name), ("pet_id", pet.get("pet_id"))):
            if m.get(k) != v:
                E(f"{mid}: {k} {m.get(k)!r} != {v!r}")
        author = by_id.get(m.get("user_id"))
        if not author:
            E(f"{mid}: user_id {m.get('user_id')!r} is not a caregiver of this pet")
        elif author.get("role") == "viewer":
            E(f"{mid}: {author['user_id']} is a viewer and cannot record notes")
        elif author.get("valid_until") and "submitted_at" in m and iso(m["submitted_at"]) > iso(author["valid_until"]):
            E(f"{mid}: {author['user_id']}'s access ended {author['valid_until']}, before this note")
        try:
            t = iso(m["submitted_at"])
            if not (w0 <= t.date() <= w1):
                E(f"{mid}: submitted_at {t.date()} outside scenario window {w0}..{w1}")
            if prev and t <= prev:
                E(f"{mid}: submitted_at not after the previous message")
            prev = t
        except Exception as e:
            E(f"{mid}: submitted_at {e}")
        if m.get("modality") not in ("audio", "text"):
            E(f"{mid}: modality must be audio or text")
        if m.get("modality") == "audio" and not (case / str(m.get("audio_file"))).exists():
            E(f"{mid}: audio file {m.get('audio_file')} missing")
        if m.get("reply_to") and m["reply_to"] not in ids:
            E(f"{mid}: reply_to {m['reply_to']} is not an earlier message")
        if not str(m.get("transcript", "")).strip():
            E(f"{mid}: empty transcript")
        ids.append(mid)
    sent = {m["message_id"]: iso(m["submitted_at"]) for m in msgs if "submitted_at" in m}

    # ---- photos (optional): photos_spec.jsonl rows -> photos/<photo_id>.jpg made by tools/generate_photos.py
    spec_path = case / "photos_spec.jsonl"
    if spec_path.exists():
        rows = [json.loads(line) for line in spec_path.read_text().splitlines() if line.strip()]
        pids = [r.get("photo_id") for r in rows]
        if len(set(pids)) != len(pids):
            E("photos_spec: duplicate photo_id")
        if sum(1 for r in rows if not r.get("message_id")) > 1:
            E("photos_spec: more than one profile photo (message_id null)")
        per_msg: dict[str, int] = {}
        for r in rows:
            mid = r.get("message_id")
            if mid and mid not in ids:
                E(f"photo {r.get('photo_id')}: message {mid} is not in messages.jsonl")
            if mid:
                per_msg[mid] = per_msg.get(mid, 0) + 1
            if not str(r.get("prompt", "")).strip():
                E(f"photo {r.get('photo_id')}: empty prompt")
            if not (case / "photos" / f"{r.get('photo_id')}.jpg").exists():
                E(f"photo {r.get('photo_id')}: photos/{r.get('photo_id')}.jpg not generated (tools/generate_photos.py)")
        for mid, n in per_msg.items():
            if n > 4:
                E(f"{mid}: {n} photos, the app takes at most 4 per note")
        if not pet.get("appearance"):
            E("pet.appearance missing (every photo prompt that shows the pet uses it)")

    # ---- gold spec
    try:
        spec = json.loads((case / "gold_spec.json").read_text())["messages"]
    except Exception as e:
        return errs + [f"cannot read gold_spec.json: {e}"]
    if [g.get("message_id") for g in spec] != ids:
        E("gold_spec message ids do not match messages.jsonl one-to-one, in order")
    timeline: dict[str, dict] = {}
    clarify_msgs = set()

    def check_event(where, ev):
        et = ev.get("event_type")
        if et not in types:
            E(f"{where}: event_type {et!r} is not available for this pet (packs: {conditions.codes_of(pet.get('conditions'))})")
            return
        extra = set(ev.get("attributes", {})) - set(types[et]["attributes"]) - DERIVED
        if extra:
            E(f"{where}: attributes {sorted(extra)} not defined for {et}")
        if ev.get("time_certainty") not in CERTAINTY:
            E(f"{where}: time_certainty {ev.get('time_certainty')!r}")
        try:
            st = iso(ev["occurred_start"])
            if ev.get("occurred_end"):
                if iso(ev["occurred_end"]) < st:
                    E(f"{where}: occurred_end before occurred_start")
        except Exception as e:
            E(f"{where}: occurred time {e}")

    for g in spec:
        mid = g.get("message_id")
        for it in g.get("items", []):
            dec, eid = it.get("decision"), it.get("event_id")
            where = f"{mid} ({dec})"
            if dec not in DECISIONS:
                E(f"{where}: unknown decision")
                continue
            if dec == "new":
                if not eid or eid in timeline:
                    E(f"{where}: new needs a fresh event_id, got {eid!r}")
                    continue
                check_event(where, it.get("event", {}))
                try:
                    if iso(it["event"]["occurred_start"]) > sent[mid]:
                        E(f"{where}: event starts after the message was sent")
                except Exception:
                    pass
                if it.get("resolves") and it["resolves"] not in clarify_msgs:
                    E(f"{where}: resolves {it['resolves']} which is not a clarify message")
                timeline[eid] = {**it["event"], "event_id": eid}
            elif dec in ("duplicate", "supplement", "correction", "conflict"):
                if eid not in timeline:
                    E(f"{where}: target {eid!r} does not exist yet")
                    continue
                key = {"supplement": "changes", "correction": "changes", "conflict": "conflicting_values"}.get(dec)
                if key:
                    ch = it.get(key) or {}
                    if not ch:
                        E(f"{where}: {key} missing")
                    for path, pair in ch.items():
                        if not (isinstance(pair, list) and len(pair) == 2):
                            E(f"{where}: {key}.{path} must be [old, new]")
                        elif path.startswith("attributes."):
                            k = path.split(".", 1)[1]
                            if k not in types[timeline[eid]["event_type"]]["attributes"] and k not in DERIVED:
                                E(f"{where}: {path} not defined for {timeline[eid]['event_type']}")
                if dec == "conflict":
                    for who in it.get("assignees", []) + ([it["resolved_by"]] if it.get("resolved_by") else []):
                        if who not in by_id or by_id[who].get("role") == "viewer":
                            E(f"{where}: {who!r} is not a caregiver who can settle a conflict")
                    if it.get("resolved_by") and it.get("assignees") and it["resolved_by"] not in it["assignees"] \
                            and by_id.get(it["resolved_by"], {}).get("role") != "owner":
                        E(f"{where}: resolved_by {it['resolved_by']} is neither an assignee nor the owner")
                    if it.get("gold_resolution") not in RESOLUTIONS:
                        E(f"{where}: gold_resolution must be one of {sorted(RESOLUTIONS)}")
                    if not it.get("clarification", {}).get("question"):
                        E(f"{where}: clarification.question missing")
                    if it.get("gold_resolution") == "use_new":
                        for path, (_, new) in it.get("conflicting_values", {}).items():
                            timeline[eid].setdefault("attributes", {})[path.split(".", 1)[-1]] = new
                if dec in ("supplement", "correction"):
                    for path, (_, new) in it.get("changes", {}).items():
                        if path.startswith("attributes."):
                            timeline[eid].setdefault("attributes", {})[path.split(".", 1)[1]] = new
                        else:
                            timeline[eid][path] = new
            elif dec == "clarify":
                check_event(where + " pending_event", it.get("pending_event", {}))
                if not it.get("clarification", {}).get("question"):
                    E(f"{where}: clarification.question missing")
                clarify_msgs.add(mid)
            elif dec == "query":
                q, ga = it.get("query", {}), it.get("gold_answer", {})
                if q.get("event_type") not in types:
                    E(f"{where}: query event_type {q.get('event_type')!r} not available for this pet")
                try:
                    since = date.fromisoformat(q["since"][:10])
                    n = sum(1 for e in timeline.values()
                            if e.get("event_type") == q.get("event_type") and iso(e["occurred_start"]).date() >= since)
                    if ga.get("count") != n:
                        E(f"{where}: gold_answer.count {ga.get('count')} but the timeline has {n} {q.get('event_type')} since {since}")
                except Exception as e:
                    E(f"{where}: query.since {e}")
                for ev_id in ga.get("evidence", []):
                    if ev_id not in ids:
                        E(f"{where}: evidence {ev_id} is not a message")

    # ---- built gold files are current
    if not errs:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp) / case.name
            shutil.copytree(case, t, ignore=shutil.ignore_patterns("audio"))
            build_gold.build(t)
            for f in GOLD_FILES:
                if not (case / f).exists() or (case / f).read_text() != (t / f).read_text():
                    E(f"{f} is missing or stale: run python tools/build_gold.py {case.relative_to(ROOT)}")
    return errs


if __name__ == "__main__":
    targets = sorted(p for p in CASES.iterdir() if (p / "gold_spec.json").exists()) if sys.argv[1:] == ["--all"] \
        else [Path(a).resolve() for a in sys.argv[1:]]
    if not targets:
        sys.exit(__doc__)
    bad = 0
    for c in targets:
        errs = validate(c)
        bad += bool(errs)
        print(f"{'OK  ' if not errs else 'FAIL'} {c.name}" + "".join(f"\n     - {e}" for e in errs))
    sys.exit(1 if bad else 0)
