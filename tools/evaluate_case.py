"""Offline evaluation of the Record & Reconcile agent against a case's gold annotations.
No database, no containers: runs the same pipeline code on an in-memory store.

    python tools/evaluate_case.py data/observations/case01            # rule-based baseline
    LLM_API_KEY=sk-... python tools/evaluate_case.py data/observations/case01   # LLM extractor

Metrics: decision accuracy per item, event-type accuracy, occurrence-day accuracy,
final-timeline match (events, versions, uncertain fields), query answer correctness.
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
    def __init__(self, baselines):
        self.events, self.versions, self.evidence, self.pending, self.baselines = {}, [], [], {}, baselines
        self.order = []

    def history(self, pet_id, start, end):
        out = []
        for e in self.events.values():
            s = datetime.fromisoformat(e["occurred_start"])
            if start <= s <= end:
                out.append(copy.deepcopy(e))
        return out

    def get_event(self, eid):
        return copy.deepcopy(self.events[eid])

    def create_event(self, pet_id, fields, mid, quote):
        eid = f"ev{len(self.events) + 1}"
        self.events[eid] = {**fields, "event_id": eid, "version": 1, "status": "confirmed", "uncertain_fields": []}
        self.order.append(eid)
        self.evidence.append((eid, mid, "new"))
        return eid

    def update_event(self, eid, changes, ctype, mid, quote, uncertain=None, changed_by=None):
        e = self.events[eid]
        for path, (_, new) in changes.items():
            setp(e, path, new)
        e["version"] += 1
        if uncertain:
            e["uncertain_fields"] = sorted(set(e["uncertain_fields"]) | set(uncertain))
        self.evidence.append((eid, mid, ctype))

    def add_evidence(self, eid, mid, rel, quote):
        self.evidence.append((eid, mid, rel))

    def add_pending(self, mid, kind, dec, target, cand, q, opts, assignees=()):
        pid = len(self.pending) + 1
        self.pending[pid] = {"pending_id": pid, "message_id": mid, "kind": kind, "decision": dec,
                             "target_event_id": target, "candidate": copy.deepcopy(cand), "question": q, "state": "open"}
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

    def events_of_type(self, pet_id, et, since):
        return [copy.deepcopy(e) for e in self.events.values()
                if e["event_type"] == et and datetime.fromisoformat(e["occurred_start"]) >= since]


def main(case_dir):
    case = Path(case_dir)
    profile = json.load(open(case / "pet_profile.json"))
    msgs = [json.loads(l) for l in open(case / "messages.jsonl")]
    gold = {g["message_id"]: g for g in map(json.loads, open(case / "events_gold.jsonl"))}
    clar_gold = {c["message_id"]: c for c in map(json.loads, open(case / "clarifications_gold.jsonl"))}
    store = MemStore(profile["pet"]["baseline_measurements"])
    store.pet_conditions = profile["pet"].get("conditions", [])
    gold2sys, rows, n_ok, n = {}, [], 0, 0

    for m in msgs:
        msg = {"message_id": m["message_id"], "pet_id": profile["pet"]["pet_id"], "transcript": m["transcript"],
               "submitted_at": datetime.fromisoformat(m["submitted_at"]), "reply_to": m["reply_to"]}
        res = pipeline.process_message(store, msg, auto_confirm=True)
        g_items = gold[m["message_id"]]["items"]
        sys_items = res.get("items", []) if res["status"] != "query" else [{"decision": "query"}]
        # resolve conflicts the way the gold says the user would
        for it in sys_items:
            if it.get("decision") == "conflict" and m["message_id"] in clar_gold:
                pipeline.resolve_pending(store, it["pending_id"], clar_gold[m["message_id"]]["gold_resolution"], msg)
        for gi, si in zip(g_items, sys_items + [{}] * (len(g_items) - len(sys_items))):
            ok = gi["decision"] == si.get("decision")
            if gi.get("event_id") and si.get("event_id"):
                if gi["decision"] == "new":
                    gold2sys[gi["event_id"]] = si["event_id"]
                ok = ok and gold2sys.get(gi["event_id"]) == si["event_id"]
            n += 1; n_ok += ok
            rows.append((m["message_id"], gi["decision"], si.get("decision"), "OK" if ok else "MISS"))
        if res["status"] == "query" and g_items[0]["decision"] == "query":   # a wrong "query" is already a MISS
            ga = g_items[0]["gold_answer"]
            ans = res["answer"]
            q_ok = len(ans["events"]) == ga["count"] and ans.get("last") == gold2sys.get(ga["last"].split(":")[0].split(" ")[0])
            rows[-1] = (m["message_id"], "query", "query", "OK" if q_ok else "MISS")
            n_ok -= 1 - q_ok
            print("\nQuery answer:\n" + ans["text"] + "\n")

    final_gold = json.loads(open(case / "timeline_gold.jsonl").read().strip().splitlines()[-1])["events"]
    t_ok = 0
    for ge in final_gold:
        se = store.events.get(gold2sys.get(ge["event_id"]))
        match = bool(se) and se["event_type"] == ge["event_type"] and se["occurred_start"][:10] == ge["occurred_start"][:10] \
            and se["version"] == ge["version"] and sorted(se["uncertain_fields"]) == sorted(ge["uncertain_fields"])
        t_ok += match
        if not match:
            print("timeline mismatch", ge["event_id"], se)

    print(f"{'msg':5} {'gold':11} {'system':11}")
    for r in rows:
        print(f"{r[0]:5} {r[1]:11} {str(r[2]):11} {r[3]}")
    print(f"\nDecision accuracy: {n_ok}/{n}   Final timeline events matched: {t_ok}/{len(final_gold)}   "
          f"System events: {len(store.events)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data/observations/case01"))
