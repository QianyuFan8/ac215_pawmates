"""Build a case's gold annotations from its hand-written spec.

    python tools/build_gold.py data/observations/<case_id>        # one case
    python tools/build_gold.py --all                              # every case that has a gold_spec.json

Input  <case>/gold_spec.json  {"messages": [{"message_id", "items": [...]}]}, one entry per message, in order.
       Item decisions: new | duplicate | supplement | correction | conflict | clarify | query
       A conflict may name `assignees` (the caregivers who must settle it) and `resolved_by` (who did).
Output <case>/events_gold.jsonl     what the agent should extract and decide, per message
       <case>/timeline_gold.jsonl   the expected event timeline after each message
       <case>/clarifications_gold.jsonl, <case>/queries_gold.jsonl

Versions follow the agent (app/agent/pipeline.py): new = v1; correction, supplement, and a conflict
resolved with mark_uncertain or use_new add a version; duplicate and keep_existing only add evidence.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "data/observations"


def set_path(d, path, value):
    keys = path.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def build(case: Path) -> str:
    gold = json.loads((case / "gold_spec.json").read_text())["messages"]
    timeline, snapshots, clar, queries = {}, [], [], []
    for g in gold:
        mid = g["message_id"]
        for it in g["items"]:
            dec, eid = it["decision"], it.get("event_id")
            if dec == "new":
                ev = copy.deepcopy(it["event"])
                ev.update({"event_id": eid, "version": 1, "status": "confirmed",
                           "evidence": [mid] + ([it["resolves"]] if it.get("resolves") else []), "uncertain_fields": []})
                timeline[eid] = ev
            elif dec in ("correction", "supplement"):
                ev = timeline[eid]
                for path, (_, new) in it["changes"].items():
                    set_path(ev, path, new)
                ev["version"] += 1
                ev["evidence"].append(mid)
            elif dec == "duplicate":
                timeline[eid]["evidence"].append(mid)
            elif dec == "conflict":
                ev = timeline[eid]
                ev["evidence"].append(mid)
                res = it["gold_resolution"]
                if res == "mark_uncertain":
                    ev["uncertain_fields"] = sorted(set(ev["uncertain_fields"]) | set(it["conflicting_values"]))
                    ev["version"] += 1
                elif res == "use_new":
                    for path, (_, new) in it["conflicting_values"].items():
                        set_path(ev, path, new)
                    ev["version"] += 1
                if it.get("conflict_note"):
                    ev["conflict_note"] = it["conflict_note"]
                clar.append({"message_id": mid, **it["clarification"], "gold_resolution": res,
                             **{k: it[k] for k in ("assignees", "resolved_by") if k in it}})
            elif dec == "clarify":
                clar.append({"message_id": mid, **it["clarification"], "pending_event": it["pending_event"]})
            elif dec == "query":
                queries.append({"message_id": mid, **it["query"], "gold_answer": it["gold_answer"]})
            else:
                raise ValueError(f"{case.name} {mid}: unknown decision {dec!r}")
        snapshots.append({"after_message": mid,
                          "events": sorted(copy.deepcopy(list(timeline.values())), key=lambda e: e["occurred_start"])})

    def write(name, rows):
        with open(case / name, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    write("events_gold.jsonl", gold)
    write("timeline_gold.jsonl", snapshots)
    write("clarifications_gold.jsonl", clar)
    write("queries_gold.jsonl", queries)
    return f"{case.name}: {len(gold)} messages, {len(timeline)} final events, {len(clar)} clarifications, {len(queries)} queries"


if __name__ == "__main__":
    targets = sorted(p.parent for p in CASES.glob("*/gold_spec.json")) if sys.argv[1:] == ["--all"] else [Path(a) for a in sys.argv[1:]]
    if not targets:
        sys.exit(__doc__)
    for c in targets:
        print(build(c))
