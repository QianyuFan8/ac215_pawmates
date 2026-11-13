"""Record & Reconcile workflow (proposal Path 1: 3A -> 7A), store-agnostic.

  transcript -> extract (3A) -> SQL history (4A) -> decide (5A)
             -> clarify / confirm with caregiver (6A) -> commit version + evidence (7A)

`store` is any object implementing the Store protocol below: PgStore (app/agent/pg_store.py)
in the service, MemStore (tools/evaluate_case.py) for offline evaluation.

Several caregivers per pet (msg["user_id"] = the note's author):
  - decide + apply for one pet run under `store.pet_lock(pet_id)` (when the store has one), so two caregivers
    reporting the same episode at the same moment cannot both create it; the slow extraction stays outside the lock
  - a pending item records who should answer it (`assignees`); a correction of another caregiver's value is a
    conflict assigned to them (reconcile.decide)
  - confirming a "new" proposal re-checks the history first: if another caregiver logged the episode meanwhile,
    the note is added to their event as a duplicate instead of creating a second one
  - a proposal made against an older version of its target event is refused (StaleProposal), except discarding it
"""
import copy
from contextlib import nullcontext
from datetime import datetime, timedelta
from typing import Protocol

from . import extract as ex
from . import reconcile, timeparse

AUTO_COMMIT = {"duplicate"}   # everything else waits for a tap on "Confirm" unless auto_confirm=True
LEAVES_EVENT_AS_IS = {"discard", "keep_existing"}


class StaleProposal(Exception):
    """The target event changed after the proposal was made (another caregiver updated it)."""

    def __init__(self, current: int, proposed: int):
        super().__init__(f"Someone updated this event since (now v{current}, this proposal was made against "
                         f"v{proposed}). Discard it and record the note again.")
        self.current, self.proposed = current, proposed


class AlreadyResolved(Exception):
    """Someone else answered this pending item first."""


class Store(Protocol):
    def history(self, pet_id: str, start: datetime, end: datetime) -> list[dict]: ...
    def get_event(self, event_id: str) -> dict: ...
    def create_event(self, pet_id: str, fields: dict, message_id: str, quote: str) -> str: ...
    def update_event(self, event_id: str, changes: dict, change_type: str, message_id: str, quote: str,
                     uncertain: list[str] | None = None, changed_by: str | None = None) -> None: ...
    def add_evidence(self, event_id: str, message_id: str, relation: str, quote: str) -> None: ...
    def add_pending(self, message_id: str, kind: str, decision: str, target: str | None,
                    candidate: dict, question: str | None, options: list, assignees: list[str] = ()) -> int: ...
    def open_pending_for(self, message_id: str) -> list[dict]: ...
    def get_pending(self, pending_id: int) -> dict: ...
    def close_pending(self, pending_id: int, resolution: dict) -> None: ...
    def baseline(self, pet_id: str, m_type: str, before: datetime) -> dict | None: ...
    def events_of_type(self, pet_id: str, event_type: str, since: datetime) -> list[dict]: ...
    def conditions(self, pet_id: str) -> list: ...   # the pet's conditions -> its event types (app/conditions)
    # optional: def pet_lock(self, pet_id: str) -> ContextManager


def _lock(store, pet_id: str):
    return store.pet_lock(pet_id) if hasattr(store, "pet_lock") else nullcontext()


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


def _history_around(store: Store, pet_id: str, cand: dict) -> list[dict]:
    t0 = datetime.fromisoformat(cand["occurred_start"])
    return store.history(pet_id, t0 - reconcile.WINDOW, t0 + reconcile.WINDOW)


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


def _pend_conflict(store: Store, msg: dict, cand: dict, d: dict, cues: dict) -> int:
    pid = store.add_pending(msg["message_id"], "conflict", "conflict", d["target_event_id"],
                            {**cand, "_decision": d, "_cues": cues}, d["question"],
                            ["keep_existing", "use_new", "mark_uncertain"], assignees=d.get("assignees", []))
    store.add_evidence(d["target_event_id"], msg["message_id"], "conflict", cand.get("quote", ""))
    return pid


def process_message(store: Store, msg: dict, auto_confirm: bool = False) -> dict:
    """msg: {message_id, pet_id, transcript, submitted_at (datetime), reply_to, user_id?, author_name?}"""
    pet_id, ref = msg["pet_id"], msg["submitted_at"]
    author, author_name = msg.get("user_id"), msg.get("author_name")
    conds = store.conditions(pet_id) if hasattr(store, "conditions") else None
    plan = store.care_plan(pet_id) if hasattr(store, "care_plan") else None

    # --- answer to an earlier clarification ---------------------------------------------
    if msg.get("reply_to"):
        pend = store.open_pending_for(msg["reply_to"])
        if pend:
            p = pend[0]
            reply = ex.extract(msg["transcript"], ref, reply_mode=True, conditions=conds, care_plan=plan)
            cand = copy.deepcopy(p["candidate"])
            r = reply["candidates"][0] if reply["candidates"] else {}
            for k in ("occurred_start", "occurred_end", "time_certainty", "time_text"):
                if r.get(k):
                    cand[k] = r[k]
            cand["attributes"].update({k: v for k, v in r.get("attributes", {}).items() if v})
            cand["quote"] = (cand.get("quote", "") + " | " + msg["transcript"]).strip(" |")
            with _lock(store, pet_id):
                d = reconcile.decide(cand, _history_around(store, pet_id, cand), reply["cues"], author, author_name)
                if d["decision"] == "clarify":
                    return {"message_id": msg["message_id"], "status": "needs_clarification", "items": [d]}
                if d["decision"] == "conflict":
                    pid = _pend_conflict(store, msg, cand, d, reply["cues"])
                    store.close_pending(p["pending_id"], {"answered_by": msg["message_id"], "decision": "conflict",
                                                          "pending_id": pid})
                    return {"message_id": msg["message_id"], "status": "needs_confirmation",
                            "items": [{**d, "pending_id": pid}]}
                res = _apply(store, pet_id, msg, cand, d)
                store.add_evidence(res["event_id"], msg["reply_to"], "clarification", p["candidate"].get("quote", ""))
                store.close_pending(p["pending_id"], {"answered_by": msg["message_id"], **res})
            return {"message_id": msg["message_id"], "status": "done", "items": [res]}

    # --- regular note -----------------------------------------------------------------------
    x = ex.extract(msg["transcript"], ref, conditions=conds, care_plan=plan)            # slow (LLM): outside the lock
    if x.get("is_question"):
        return {"message_id": msg["message_id"], "status": "query", "answer": answer_query(store, pet_id, x["query"], ref)}

    items, status = [], "done"
    created = set()   # events this note itself just created
    with _lock(store, pet_id):
        for cand in x["candidates"]:
            if not cand.get("event_type"):
                continue
            _enrich(store, pet_id, cand)
            # facts stated together in one note (e.g. "finished her breakfast and most of her dinner") are separate
            # facts, never a conflict or duplicate of each other: compare only against what was there before this note
            hist = [e for e in _history_around(store, pet_id, cand) if e["event_id"] not in created]
            d = reconcile.decide(cand, hist, x["cues"], author, author_name)
            dec = d["decision"]
            if dec == "clarify":
                pid = store.add_pending(msg["message_id"], "clarify", dec, d.get("target_event_id"), cand, d["question"], [])
                items.append({**d, "pending_id": pid}); status = "needs_clarification"
            elif dec == "conflict":
                pid = _pend_conflict(store, msg, cand, d, x["cues"])
                items.append({**d, "pending_id": pid}); status = "needs_confirmation"
            elif auto_confirm or dec in AUTO_COMMIT:
                res = _apply(store, pet_id, msg, cand, d)
                if dec == "new":
                    created.add(res["event_id"])
                items.append(res)
            else:
                pid = store.add_pending(msg["message_id"], "confirm", dec, d.get("target_event_id"),
                                        {**cand, "_decision": d, "_cues": x["cues"]}, None, ["confirm", "discard"])
                items.append({**d, "pending_id": pid, "candidate": cand}); status = "needs_confirmation"
    return {"message_id": msg["message_id"], "status": status, "items": items, "extraction": x}


def _alt_path(path: str) -> str:
    """Where the competing values of a field are kept when the caregivers mark it uncertain."""
    return f"{path}_alternatives" if path.startswith("attributes.") else "attributes.time_alternatives"


def _conflicting_values(p: dict, ev: dict) -> dict:
    """path -> [existing, proposed]. Older pending rows (before multi-caregiver) carry no _decision: recompute."""
    cand = p["candidate"]
    cv = (cand.get("_decision") or {}).get("conflicting_values")
    if cv:
        return cv
    _, changed = reconcile._attr_diff(cand["attributes"], ev["attributes"])
    k = next(iter(changed))
    return {f"attributes.{k}": changed[k]}


def _current(ev: dict, path: str):
    d = ev
    for k in path.split("."):
        d = (d or {}).get(k)
    return d


def resolve_pending(store: Store, pending_id: int, choice: str, msg_for_apply: dict) -> dict:
    """choice: confirm | discard | keep_existing | use_new | mark_uncertain.
    msg_for_apply: {message_id, pet_id} of the note that raised it, + user_id of whoever is resolving it."""
    pet_id, resolver = msg_for_apply["pet_id"], msg_for_apply.get("user_id")
    with _lock(store, pet_id):
        p = store.get_pending(pending_id)          # read under the lock: two caregivers may tap at the same moment
        if p["state"] != "open":
            raise AlreadyResolved(pending_id)
        if p["kind"] not in ("confirm", "conflict"):
            raise ValueError("clarifications are resolved by replying with reply_to")
        cand = p["candidate"]
        if p.get("target_event_id") and p.get("target_version") and choice not in LEAVES_EVENT_AS_IS:
            cur = store.get_event(p["target_event_id"])["version"]
            if cur != p["target_version"]:
                raise StaleProposal(cur, p["target_version"])
        if p["kind"] == "confirm":
            if choice == "discard":
                store.close_pending(pending_id, {"choice": "discard"}); return {"decision": "discarded"}
            d = cand["_decision"]
            if d["decision"] == "new":
                # another caregiver may have logged this episode while the proposal waited (events this same note
                # created - another fact confirmed a moment ago - are not "someone else's" and are left out)
                hist = [e for e in _history_around(store, pet_id, cand) if p["message_id"] not in e.get("_messages", [])]
                again = reconcile.decide(cand, hist, cand.get("_cues") or {})
                if again["decision"] == "duplicate":
                    res = {**_apply(store, pet_id, msg_for_apply, cand, again), "redecided_from": "new"}
                    store.close_pending(pending_id, {"choice": choice, **res})
                    return res
            res = _apply(store, pet_id, msg_for_apply, cand, d)
        else:
            ev = store.get_event(p["target_event_id"])
            cv = _conflicting_values(p, ev)
            if choice == "use_new":
                store.update_event(ev["event_id"], {k: [_current(ev, k), new] for k, (_, new) in cv.items()},
                                   "conflict_resolution", p["message_id"], cand.get("quote", ""), changed_by=resolver)
            elif choice == "mark_uncertain":
                alts = {_alt_path(k): [None, [_current(ev, k), new]] for k, (_, new) in cv.items() if k != "time_text"}
                store.update_event(ev["event_id"], alts, "conflict_resolution", p["message_id"], cand.get("quote", ""),
                                   uncertain=[k for k in cv if k != "time_text"], changed_by=resolver)
            res = {"decision": f"conflict:{choice}", "event_id": ev["event_id"]}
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
