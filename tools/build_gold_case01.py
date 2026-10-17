"""Builds the gold annotations for fckd_case01 (events, timeline snapshots, clarifications,
query answers). Edit the EVENT/DECISION tables below, then re-run:

    python tools/build_gold_case01.py
"""
import copy
import json
from pathlib import Path

CASE = Path(__file__).resolve().parents[1] / "data/observations/fckd_case01"

# ---- per-message gold: what the agent should extract and decide ----------------------
# decision ∈ new | duplicate | supplement | correction | conflict | clarify | query
GOLD = [
    {"message_id": "m01", "items": [
        {"decision": "new", "event_id": "E1", "event": {
            "event_type": "vomiting", "occurred_start": "2026-09-21T19:00:00-04:00", "occurred_end": None,
            "time_certainty": "approx", "time_text": "this evening, around seven, right after dinner",
            "attributes": {"count": 1, "content": "undigested food", "context": "after dinner"}}}]},
    {"message_id": "m02", "items": [
        {"decision": "new", "event_id": "E2", "event": {
            "event_type": "appetite", "occurred_start": "2026-09-22T07:30:00-04:00", "occurred_end": None,
            "time_certainty": "part_of_day", "time_text": "at breakfast",
            "attributes": {"meal": "breakfast", "fraction_eaten": 0.5, "food": "renal diet", "trend": "decreased"}}},
        {"decision": "new", "event_id": "E3", "event": {
            "event_type": "urination", "occurred_start": "2026-09-21T21:00:00-04:00", "occurred_end": "2026-09-22T08:00:00-04:00",
            "time_certainty": "window", "time_text": "found this morning (overnight)",
            "attributes": {"clump_count": 3, "clump_size": "big", "trend": "increased"}}}]},
    {"message_id": "m03", "items": [
        {"decision": "correction", "event_id": "E1",
         "changes": {"occurred_start": ["2026-09-21T19:00:00-04:00", "2026-09-21T20:00:00-04:00"],
                     "time_text": ["this evening, around seven, right after dinner", "around eight, right after owner got home"],
                     "attributes.content": ["undigested food", "undigested food; white foam"]},
         "note": "Explicit correction of time (7pm -> 8pm) plus a supplement (foam). One new version."}]},
    {"message_id": "m04", "items": [
        {"decision": "new", "event_id": "E4", "event": {
            "event_type": "fluid_therapy", "occurred_start": "2026-09-23T19:00:00-04:00", "occurred_end": "2026-09-23T23:59:00-04:00",
            "time_certainty": "part_of_day", "time_text": "last night",
            "attributes": {"route": "subcutaneous", "volume_ml": 100, "tolerance": "calm", "prescribed": True}}}]},
    {"message_id": "m05", "items": [
        {"decision": "clarify", "event_id": None, "pending_event": {
            "event_type": "vomiting", "occurred_start": "2026-09-22T00:00:00-04:00", "occurred_end": "2026-09-24T23:59:00-04:00",
            "time_certainty": "ambiguous", "time_text": "the other day",
            "attributes": {"count": 1, "content": "clear liquid", "amount": "small"}},
         "clarification": {
             "reason": ["ambiguous_time", "possible_duplicate_of:E1"],
             "question": "Which day did this happen, and is it the same vomit you logged for Monday evening (Sep 21) or a different one?"}}]},
    {"message_id": "m06", "items": [
        {"decision": "new", "event_id": "E5", "resolves": "m05", "event": {
            "event_type": "vomiting", "occurred_start": "2026-09-22T06:00:00-04:00", "occurred_end": "2026-09-22T07:30:00-04:00",
            "time_certainty": "window", "time_text": "Tuesday morning, before breakfast",
            "attributes": {"count": 1, "content": "clear liquid", "amount": "small"}},
         "note": "Similar-but-separate: same type as E1 and within 12 h, but the owner states it is a different episode."}]},
    {"message_id": "m07", "items": [
        {"decision": "new", "event_id": "E6", "event": {
            "event_type": "weight", "occurred_start": "2026-09-27T09:00:00-04:00", "occurred_end": None,
            "time_certainty": "part_of_day", "time_text": "this morning",
            "attributes": {"value": 9.1, "unit": "lb", "method": "baby scale (home)",
                           "compared_to": {"value": 9.6, "unit": "lb", "date": "2026-08-28", "source": "pet_profile.baseline"},
                           "change_lb": -0.5, "change_pct": -5.2}}}]},
    {"message_id": "m08", "items": [
        {"decision": "duplicate", "event_id": "E1",
         "note": "Repeats E1 (Monday evening, foamy, after owner got home). No new fields; add m08 as extra evidence only."}]},
    {"message_id": "m09", "items": [
        {"decision": "new", "event_id": "E7", "event": {
            "event_type": "water_intake", "occurred_start": "2026-09-29T00:00:00-04:00", "occurred_end": "2026-09-29T23:59:00-04:00",
            "time_certainty": "day", "time_text": "today",
            "attributes": {"amount_bowls": 2, "trend": "increased", "basis": "refilled bowl twice"}}}]},
    {"message_id": "m10", "items": [
        {"decision": "conflict", "event_id": "E7",
         "conflicting_values": {"attributes.amount_bowls": [2, 1]},
         "reporter": "partner (relayed by owner)",
         "clarification": {
             "reason": ["value_conflict_without_correction_cue"],
             "question": "On Sep 29 you logged about two bowls of water; your partner says about one. Which should I keep, or should I mark the amount as uncertain?"},
         "gold_resolution": "mark_uncertain",
         "note": "Not an explicit correction (no 'actually', relayed by someone else). Must not overwrite silently."}]},
    {"message_id": "m11", "items": [
        {"decision": "new", "event_id": "E8", "event": {
            "event_type": "appetite", "occurred_start": "2026-09-30T00:00:00-04:00", "occurred_end": "2026-09-30T23:59:00-04:00",
            "time_certainty": "day", "time_text": "today",
            "attributes": {"meal": "breakfast+dinner", "fraction_eaten": 0.9, "trend": "improved"}},
         "note": "New day, >72 h after E2: a new appetite event, not a correction of E2."}]},
    {"message_id": "m12", "items": [
        {"decision": "query", "event_id": None,
         "query": {"intent": "count_and_last", "event_type": "vomiting", "since": "2026-09-20"},
         "gold_answer": {
             "count": 2,
             "episodes": ["E1: Mon Sep 21, around 8 pm (corrected from 7 pm), undigested food with white foam",
                          "E5: Tue Sep 22, morning before breakfast, small amount of clear liquid"],
             "last": "E5 - Tue Sep 22, morning before breakfast",
             "evidence": ["m01", "m03", "m05", "m06", "m08"]}}]},
]


def set_path(d, path, value):
    keys = path.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def main():
    timeline, snapshots, clar, queries = {}, [], [], []
    for g in GOLD:
        mid = g["message_id"]
        for it in g["items"]:
            dec, eid = it["decision"], it.get("event_id")
            if dec == "new":
                ev = copy.deepcopy(it["event"])
                ev.update({"event_id": eid, "version": 1, "status": "confirmed",
                           "evidence": [mid] + ([it["resolves"]] if it.get("resolves") else []), "uncertain_fields": []})
                timeline[eid] = ev
            elif dec == "correction":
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
                ev["uncertain_fields"] = list(it["conflicting_values"].keys())
                ev["version"] += 1  # conflict_resolution (mark_uncertain) is a new version
                ev["conflict_note"] = "owner: 2 bowls; partner (relayed): 1 bowl"
                clar.append({"message_id": mid, **it["clarification"], "gold_resolution": it["gold_resolution"]})
            elif dec == "clarify":
                clar.append({"message_id": mid, **it["clarification"], "pending_event": it["pending_event"]})
            elif dec == "query":
                queries.append({"message_id": mid, **it["query"], "gold_answer": it["gold_answer"]})
        snapshots.append({"after_message": mid,
                          "events": sorted(copy.deepcopy(list(timeline.values())), key=lambda e: e["occurred_start"])})

    with open(CASE / "events_gold.jsonl", "w") as f:
        for g in GOLD:
            f.write(json.dumps(g) + "\n")
    with open(CASE / "timeline_gold.jsonl", "w") as f:
        for s in snapshots:
            f.write(json.dumps(s) + "\n")
    with open(CASE / "clarifications_gold.jsonl", "w") as f:
        for c in clar:
            f.write(json.dumps(c) + "\n")
    with open(CASE / "queries_gold.jsonl", "w") as f:
        for q in queries:
            f.write(json.dumps(q) + "\n")
    print(f"{len(GOLD)} messages, {len(timeline)} final events, {len(clar)} clarifications, {len(queries)} queries")


if __name__ == "__main__":
    main()
