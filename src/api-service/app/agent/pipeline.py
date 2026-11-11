"""Record & Reconcile workflow (proposal Path 1: 3A -> 7A), store-agnostic.

  transcript -> extract (3A) -> SQL history (4A) -> decide (5A)
             -> clarify / confirm with caregiver (6A) -> commit version + evidence (7A)

`store` is any object implementing the Store protocol below: PgStore (app/agent/pg_store.py)
in the service, MemStore (tools/evaluate_case.py) for offline evaluation.
"""
import copy
from datetime import datetime, timedelta
from typing import Protocol

from . import extract as ex
from . import reconcile, timeparse

AUTO_COMMIT = {"duplicate"}   # everything else waits for a tap on "Confirm" unless auto_confirm=True


class Store(Protocol):
    def history(self, pet_id: str, start: datetime, end: datetime) -> list[dict]: ...
    def get_event(self, event_id: str) -> dict: ...
    def create_event(self, pet_id: str, fields: dict, message_id: str, quote: str) -> str: ...
    def update_event(self, event_id: str, changes: dict, change_type: str, message_id: str, quote: str,
                     uncertain: list[str] | None = None) -> None: ...
    def add_evidence(self, event_id: str, message_id: str, relation: str, quote: str) -> None: ...
    def add_pending(self, message_id: str, kind: str, decision: str, target: str | None,
                    candidate: dict, question: str | None, options: list) -> int: ...
    def open_pending_for(self, message_id: str) -> list[dict]: ...
    def get_pending(self, pending_id: int) -> dict: ...
    def close_pending(self, pending_id: int, resolution: dict) -> None: ...
    def baseline(self, pet_id: str, m_type: str, before: datetime) -> dict | None: ...
    def events_of_type(self, pet_id: str, event_type: str, since: datetime) -> list[dict]: ...
    def conditions(self, pet_id: str) -> list: ...   # the pet's conditions -> its event types (app/conditions)


def _enrich(store: Store, pet_id: str, cand: dict):
    """Derived fields that need history, e.g. weight change vs last vet weight."""
    if cand["event_type"] == "weight" and "value" in cand["attributes"]:
        b = store.baseline(pet_id, "weight", datetime.fromisoformat(cand["occurred_start"]))
        if b:
            v, bv = cand["attributes"]["value"], float(b["value"])
            cand["attributes"]["compared_to"] = {"value": bv, "unit": b["unit"], "date": str(b["measured_on"])}
            cand["attributes"]["change_lb"] = round(v - bv, 2)
            cand["attributes"]["change_pct"] = round((v - bv) / bv * 100, 1)
        cand["attributes"].pop("stated_previous", None)


def _apply(store: Store, pet_id: str, msg: dict, cand: dict, d: dict) -> dict:
    mid, quote = msg["message_id"], cand.get("quote", "")
    dec = d["decision"]
    if dec == "new":
        fields = {k: cand.get(k) for k in ("event_type", "occurred_start", "occurred_end", "time_certainty", "time_text")}
        fields["attributes"] = cand.get("attributes", {})
        eid = store.create_event(pet_id, fields, mid, quote)
        return {"decision": "new", "event_id": eid}
    if dec == "duplicate":
        store.add_evidence(d["target_event_id"], mid, "duplicate", quote)
        return {"decision": "duplicate", "event_id": d["target_event_id"]}
    if dec in ("supplement", "correction"):
        store.update_event(d["target_event_id"], d["changes"], dec, mid, quote)
        return {"decision": dec, "event_id": d["target_event_id"], "changes": d["changes"]}
    raise ValueError(dec)


def process_message(store: Store, msg: dict, auto_confirm: bool = False) -> dict:
    """msg: {message_id, pet_id, transcript, submitted_at (datetime), reply_to}"""
    pet_id, ref = msg["pet_id"], msg["submitted_at"]
    conds = store.conditions(pet_id) if hasattr(store, "conditions") else None

    # --- answer to an earlier clarification ---------------------------------------------
    if msg.get("reply_to"):
        pend = store.open_pending_for(msg["reply_to"])
        if pend:
            p = pend[0]
            reply = ex.extract(msg["transcript"], ref, reply_mode=True, conditions=conds)
            cand = copy.deepcopy(p["candidate"])
            r = reply["candidates"][0] if reply["candidates"] else {}
            for k in ("occurred_start", "occurred_end", "time_certainty", "time_text"):
                if r.get(k):
                    cand[k] = r[k]
            cand["attributes"].update({k: v for k, v in r.get("attributes", {}).items() if v})
            cand["quote"] = (cand.get("quote", "") + " | " + msg["transcript"]).strip(" |")
            hist = store.history(pet_id, datetime.fromisoformat(cand["occurred_start"]) - reconcile.WINDOW,
                                 datetime.fromisoformat(cand["occurred_start"]) + reconcile.WINDOW)
            d = reconcile.decide(cand, hist, reply["cues"])
            if d["decision"] == "clarify":
                return {"message_id": msg["message_id"], "status": "needs_clarification", "items": [d]}
            res = _apply(store, pet_id, msg, cand, d)
            store.add_evidence(res["event_id"], msg["reply_to"], "clarification", p["candidate"].get("quote", ""))
            store.close_pending(p["pending_id"], {"answered_by": msg["message_id"], **res})
            return {"message_id": msg["message_id"], "status": "done", "items": [res]}

    # --- regular note -----------------------------------------------------------------------
    x = ex.extract(msg["transcript"], ref, conditions=conds)
    if x.get("is_question"):
        return {"message_id": msg["message_id"], "status": "query", "answer": answer_query(store, pet_id, x["query"], ref)}

    items, status = [], "done"
    created = set()   # events this note itself just created
    for cand in x["candidates"]:
        if not cand.get("event_type"):
            continue
        _enrich(store, pet_id, cand)
        t0 = datetime.fromisoformat(cand["occurred_start"])
        # facts stated together in one note (e.g. "finished her breakfast and most of her dinner") are separate
        # facts, never a conflict or duplicate of each other: compare only against what was there before this note
        hist = [e for e in store.history(pet_id, t0 - reconcile.WINDOW, t0 + reconcile.WINDOW) if e["event_id"] not in created]
        d = reconcile.decide(cand, hist, x["cues"])
        dec = d["decision"]
        if dec == "clarify":
            pid = store.add_pending(msg["message_id"], "clarify", dec, d.get("target_event_id"), cand, d["question"], [])
            items.append({**d, "pending_id": pid}); status = "needs_clarification"
        elif dec == "conflict":
            pid = store.add_pending(msg["message_id"], "conflict", dec, d["target_event_id"], cand, d["question"],
                                    ["keep_existing", "use_new", "mark_uncertain"])
            store.add_evidence(d["target_event_id"], msg["message_id"], "conflict", cand.get("quote", ""))
            items.append({**d, "pending_id": pid}); status = "needs_confirmation"
        elif auto_confirm or dec in AUTO_COMMIT:
            res = _apply(store, pet_id, msg, cand, d)
            if dec == "new":
                created.add(res["event_id"])
            items.append(res)
        else:
            pid = store.add_pending(msg["message_id"], "confirm", dec, d.get("target_event_id"),
                                    {**cand, "_decision": d}, None, ["confirm", "discard"])
            items.append({**d, "pending_id": pid, "candidate": cand}); status = "needs_confirmation"
    return {"message_id": msg["message_id"], "status": status, "items": items, "extraction": x}


def resolve_pending(store: Store, pending_id: int, choice: str, msg_for_apply: dict) -> dict:
    """choice: confirm | discard | keep_existing | use_new | mark_uncertain"""
    p = store.get_pending(pending_id)
    cand = p["candidate"]
    if p["kind"] == "confirm":
        if choice == "discard":
            store.close_pending(pending_id, {"choice": "discard"}); return {"decision": "discarded"}
        res = _apply(store, msg_for_apply["pet_id"], msg_for_apply, cand, cand["_decision"])
    elif p["kind"] == "conflict":
        ev = store.get_event(p["target_event_id"])
        k = next(iter(reconcile._attr_diff(cand["attributes"], ev["attributes"])[1]))
        if choice == "use_new":
            store.update_event(ev["event_id"], {f"attributes.{k}": [ev["attributes"][k], cand["attributes"][k]]},
                               "conflict_resolution", p["message_id"], cand.get("quote", ""))
        elif choice == "mark_uncertain":
            store.update_event(ev["event_id"], {f"attributes.{k}_alternatives": [None, [ev["attributes"][k], cand["attributes"][k]]]},
                               "conflict_resolution", p["message_id"], cand.get("quote", ""), uncertain=[f"attributes.{k}"])
        res = {"decision": f"conflict:{choice}", "event_id": ev["event_id"]}
    else:
        raise ValueError("clarifications are resolved by replying with reply_to")
    store.close_pending(pending_id, {"choice": choice, **res})
    return res


def answer_query(store: Store, pet_id: str, query: dict, ref: datetime) -> dict:
    """Limited historical questions answered by SQL only (no LLM)."""
    et, since = query.get("event_type"), datetime.fromisoformat(query["since"])
    if not et:
        return {"text": "I can answer questions like 'how many times did she vomit since Monday?'", "events": []}
    evs = store.events_of_type(pet_id, et, since)
    if not evs:
        return {"text": f"No {et} logged since {since:%b %-d}.", "events": []}
    last = max(evs, key=lambda e: str(e["occurred_start"]))
    lines = [f"{len(evs)} {et} episode(s) logged since {since:%b %-d}."]
    for e in sorted(evs, key=lambda e: str(e["occurred_start"])):
        lines.append(f"- {timeparse.when_text(e['occurred_start'], e.get('occurred_end'), e.get('time_certainty'))}: "
                     + ", ".join(f"{k} {v}" for k, v in e["attributes"].items() if not isinstance(v, (dict, list))))
    lines.append(f"Most recent: {timeparse.when_text(last['occurred_start'], last.get('occurred_end'), last.get('time_certainty'))}.")
    return {"text": "\n".join(lines), "events": [e["event_id"] for e in evs], "last": last["event_id"]}
