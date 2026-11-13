"""Offline evaluation of the Record & Reconcile agent against a case's gold annotations.
No database, no containers: runs the same pipeline code on an in-memory store.

    python tools/evaluate_case.py data/observations/case01            # rule-based baseline
    LLM_API_KEY=sk-... python tools/evaluate_case.py data/observations/case01   # LLM extractor

    python tools/evaluate_case.py data/observations/case12 --json   # machine-readable, for aggregation

Metrics: decision accuracy per item and per decision type, extraction recall (did the agent see the item at
all, before asking whether it decided it correctly), event-type accuracy, occurrence-day accuracy,
final-timeline match (events, versions, uncertain fields), evidence preservation, caregiver attribution,
query answer correctness, and - for cases with several caregivers - whether each conflict went to the right
people (gold `assignees`).

Every note carries its author (messages.jsonl user_id); the store records who stated each value, like PgStore,
so a correction of another caregiver's report is decided the way the service decides it.
"""
import copy
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/api-service"))
from app.agent import pipeline  # noqa: E402


def setp(d, path, v):
    ks = path.split(".")
    for k in ks[:-1]:
        d = d.setdefault(k, {})
    d[ks[-1]] = v


class MemStore:
    def __init__(self, baselines, authors=None, names=None):
        self.events, self.versions, self.evidence, self.pending, self.baselines = {}, [], [], {}, baselines
        self.order = []
        self.authors, self.names = authors or {}, names or {}      # message_id -> user_id, user_id -> name
        self.stated = {}                                             # event_id -> {"created_by", "fields"}
        self.pet_conditions: list = []                               # set by main(); default keeps a bare
        self.pet_care_plan: list = []                                # MemStore usable in unit tests

    def history(self, pet_id, start, end):
        out = []
        for e in self.events.values():
            s = datetime.fromisoformat(e["occurred_start"])
            if start <= s <= end:
                e = copy.deepcopy(e)
                if self.authors:                                     # what PgStore._with_authors adds
                    e["_authors"] = {**copy.deepcopy(self.stated[e["event_id"]]), "names": self.names}
                    e["_messages"] = [m for ev, m, _ in self.evidence if ev == e["event_id"]]
                out.append(e)
        return out

    def get_event(self, eid):
        return copy.deepcopy(self.events[eid])

    def create_event(self, pet_id, fields, mid, quote):
        eid = f"ev{len(self.events) + 1}"
        self.events[eid] = {**fields, "event_id": eid, "version": 1, "status": "confirmed", "uncertain_fields": []}
        self.stated[eid] = {"created_by": self.authors.get(mid), "fields": {}}
        self.order.append(eid)
        self.evidence.append((eid, mid, "new"))
        return eid

    def update_event(self, eid, changes, ctype, mid, quote, uncertain=None, changed_by=None):
        e = self.events[eid]
        for path, (_, new) in changes.items():
            setp(e, path, new)
            self.stated[eid]["fields"][path.removesuffix("_alternatives")] = self.authors.get(mid)
        e["version"] += 1
        if uncertain:
            e["uncertain_fields"] = sorted(set(e["uncertain_fields"]) | set(uncertain))
        self.evidence.append((eid, mid, ctype))

    def add_evidence(self, eid, mid, rel, quote):
        self.evidence.append((eid, mid, rel))

    def add_pending(self, mid, kind, dec, target, cand, q, opts, assignees=()):
        pid = len(self.pending) + 1
        self.pending[pid] = {"pending_id": pid, "message_id": mid, "kind": kind, "decision": dec,
                             "target_event_id": target, "candidate": copy.deepcopy(cand), "question": q, "state": "open",
                             "assignees": list(assignees)}
        return pid

    def open_pending_for(self, mid):
        return [p for p in self.pending.values() if p["message_id"] == mid and p["state"] == "open"]

    def get_pending(self, pid):
        return self.pending[pid]

    def close_pending(self, pid, res):
        self.pending[pid]["state"] = "resolved"

    def baseline(self, pet_id, m_type, before):
        b = [x for x in self.baselines if x["type"] == m_type and x["measured_on"] <= before.date().isoformat()]
        return {"value": b[-1]["value"], "unit": b[-1]["unit"], "measured_on": b[-1]["measured_on"]} if b else None

    def conditions(self, pet_id):
        return self.pet_conditions

    def care_plan(self, pet_id):
        return self.pet_care_plan

    def events_of_type(self, pet_id, et, since):
        return [copy.deepcopy(e) for e in self.events.values()
                if e["event_type"] == et and datetime.fromisoformat(e["occurred_start"]) >= since]


def main(case_dir, as_json: bool = False):
    case = Path(case_dir)
    profile = json.load(open(case / "pet_profile.json"))
    msgs = [json.loads(l) for l in open(case / "messages.jsonl")]
    gold = {g["message_id"]: g for g in map(json.loads, open(case / "events_gold.jsonl"))}
    clar_gold = {c["message_id"]: c for c in map(json.loads, open(case / "clarifications_gold.jsonl"))}
    carers = caregivers(profile)
    names = {c["user_id"]: c["display_name"] for c in carers}
    store = MemStore(profile["pet"]["baseline_measurements"], {m["message_id"]: m["user_id"] for m in msgs}, names)
    store.pet_conditions = profile["pet"].get("conditions", [])
    store.pet_care_plan = profile["pet"].get("care_plan_from_vet", [])
    gold2sys, rows, n_ok, n = {}, [], 0, 0
    assign_ok = assign_n = 0
    by_dec: dict[str, dict] = {}          # gold decision -> {gold, recalled, predicted}
    seen_ok = seen_n = 0                  # extraction recall: gold item got any system item
    type_ok = type_n = day_ok = day_n = 0  # over items the agent did produce
    gold_evidence = {}                     # gold event_id -> [message_id] (first evidence = who created it)

    for m in msgs:
        msg = {"message_id": m["message_id"], "pet_id": profile["pet"]["pet_id"], "transcript": m["transcript"],
               "submitted_at": datetime.fromisoformat(m["submitted_at"]), "reply_to": m["reply_to"],
               "user_id": m["user_id"], "author_name": names.get(m["user_id"])}
        res = pipeline.process_message(store, msg, auto_confirm=True)
        g_items = gold[m["message_id"]]["items"]
        sys_items = res.get("items", []) if res["status"] != "query" else [{"decision": "query"}]
        # resolve conflicts the way the gold says the user would
        for it in sys_items:
            if it.get("decision") == "conflict" and m["message_id"] in clar_gold:
                c = clar_gold[m["message_id"]]
                pipeline.resolve_pending(store, it["pending_id"], c["gold_resolution"],
                                         {**msg, "user_id": c.get("resolved_by") or m["user_id"]})
        for gi in g_items:      # did the conflict go to the right caregivers? ([] = whoever wrote the note)
            if gi["decision"] == "conflict" and "assignees" in gi:
                si = next((x for x in sys_items if x.get("decision") == "conflict"), None)
                assign_n += 1
                assign_ok += bool(si) and sorted(si.get("assignees", [])) == sorted(gi["assignees"])
        for gi, si in zip(g_items, sys_items + [{}] * (len(g_items) - len(sys_items))):
            ok = gi["decision"] == si.get("decision")
            if gi.get("event_id") and si.get("event_id"):
                if gi["decision"] == "new":
                    gold2sys[gi["event_id"]] = si["event_id"]
                ok = ok and gold2sys.get(gi["event_id"]) == si["event_id"]
            n += 1; n_ok += ok
            d = by_dec.setdefault(gi["decision"], {"gold": 0, "recalled": 0, "predicted": 0})
            d["gold"] += 1
            d["recalled"] += ok
            if si.get("decision"):
                by_dec.setdefault(si["decision"], {"gold": 0, "recalled": 0, "predicted": 0})["predicted"] += 1
            seen_n += 1
            seen_ok += si.get("decision") is not None       # anything at all, right or wrong
            rows.append((m["message_id"], gi["decision"], si.get("decision"), "OK" if ok else "MISS"))
        if res["status"] == "query" and g_items[0]["decision"] == "query":   # a wrong "query" is already a MISS
            ga = g_items[0]["gold_answer"]
            ans = res["answer"]
            q_ok = len(ans["events"]) == ga["count"] and ans.get("last") == gold2sys.get(ga["last"].split(":")[0].split(" ")[0])
            rows[-1] = (m["message_id"], "query", "query", "OK" if q_ok else "MISS")
            n_ok -= 1 - q_ok
            by_dec["query"]["recalled"] -= 1 - q_ok      # matching the decision is not answering the question
            print("\nQuery answer:\n" + ans["text"] + "\n")

    final_gold = json.loads(open(case / "timeline_gold.jsonl").read().strip().splitlines()[-1])["events"]
    t_ok = 0
    ver_ok = unc_ok = ev_ok = attr_ok = 0          # of the gold events the agent did create
    paired = 0
    mismatches = []
    for ge in final_gold:
        se = store.events.get(gold2sys.get(ge["event_id"]))
        match = bool(se) and se["event_type"] == ge["event_type"] and se["occurred_start"][:10] == ge["occurred_start"][:10] \
            and se["version"] == ge["version"] and sorted(se["uncertain_fields"]) == sorted(ge["uncertain_fields"])
        t_ok += match
        if se:
            # the sub-checks, so a mismatch says *which* part is wrong rather than only that it is
            paired += 1
            type_n += 1; type_ok += se["event_type"] == ge["event_type"]
            day_n += 1; day_ok += se["occurred_start"][:10] == ge["occurred_start"][:10]
            ver_ok += se["version"] == ge["version"]
            unc_ok += sorted(se["uncertain_fields"]) == sorted(ge["uncertain_fields"])
            # evidence preservation: the notes the gold says support this event, as a set
            sys_ev = [mid for ev, mid, _ in store.evidence if ev == se["event_id"]]
            ev_ok += sorted(set(sys_ev)) == sorted(set(ge.get("evidence", [])))
            # caregiver attribution: who the agent recorded as having created it vs the author of the
            # first note the gold cites as evidence
            gold_author = next((store.authors.get(mid) for mid in ge.get("evidence", [])), None)
            attr_ok += (store.stated.get(se["event_id"], {}).get("created_by")) == gold_author
        if not match:
            mismatches.append({"event_id": ge["event_id"], "system": se})
            print("timeline mismatch", ge["event_id"], se)

    metrics = {
        "case": case.name, "split": profile.get("split"),
        "caregivers": len(carers),
        "decision": {"ok": n_ok, "n": n},
        "extraction": {"ok": seen_ok, "n": seen_n},
        "by_decision": by_dec,
        "timeline": {"ok": t_ok, "n": len(final_gold), "paired": paired,
                     "event_type": {"ok": type_ok, "n": type_n}, "day": {"ok": day_ok, "n": day_n},
                     "version": {"ok": ver_ok, "n": paired}, "uncertain_fields": {"ok": unc_ok, "n": paired},
                     "evidence": {"ok": ev_ok, "n": paired}, "attribution": {"ok": attr_ok, "n": paired}},
        "assignees": {"ok": assign_ok, "n": assign_n},
        "system_events": len(store.events),
        "mismatches": [m["event_id"] for m in mismatches],
    }
    if as_json:
        print(json.dumps(metrics, indent=2))
        return metrics

    print(f"{'msg':5} {'gold':11} {'system':11}")
    for r in rows:
        print(f"{r[0]:5} {r[1]:11} {str(r[2]):11} {r[3]}")
    print(f"\nDecision accuracy: {n_ok}/{n}   Final timeline events matched: {t_ok}/{len(final_gold)}   "
          f"System events: {len(store.events)}" + (f"   Conflict assignees: {assign_ok}/{assign_n}" if assign_n else ""))
    print(f"Extraction (gold item produced any decision): {seen_ok}/{seen_n}")
    print("Per decision type (gold -> recalled, and how often the agent predicted it):")
    for dec in sorted(by_dec):
        d = by_dec[dec]
        print(f"  {dec:11} gold {d['gold']:2}  recalled {d['recalled']:2}  predicted {d['predicted']:2}")
    if paired:
        t = metrics["timeline"]
        print(f"Of the {paired} gold events the agent created: type {t['event_type']['ok']}/{paired}  "
              f"day {t['day']['ok']}/{paired}  version {ver_ok}/{paired}  uncertain {unc_ok}/{paired}  "
              f"evidence {ev_ok}/{paired}  attribution {attr_ok}/{paired}")
    return metrics


def caregivers(profile: dict) -> list[dict]:
    """The pet's caregivers: `caregivers` in pet_profile.json, or just the owner (`user`) for older cases."""
    if profile.get("caregivers"):
        return profile["caregivers"]
    u = profile["user"]
    return [{**u, "role": "owner", "relation": "owner"}]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0] if args else str(ROOT / "data/observations/case01"), as_json="--json" in sys.argv)
