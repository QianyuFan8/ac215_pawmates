"""PostgreSQL implementation of pipeline.Store."""
import copy
import uuid
from datetime import datetime

from .. import config
from ..db import J, q, tx


def _row(e: dict) -> dict:
    e = dict(e)
    for k in ("occurred_start", "occurred_end"):
        if isinstance(e.get(k), datetime):
            e[k] = e[k].astimezone(config.TZ).isoformat()
    e["version"] = e.pop("current_version", e.get("version"))
    for k in ("created_at", "updated_at"):
        e.pop(k, None)
    return e


def _setp(d, path, v):
    ks = path.split(".")
    for k in ks[:-1]:
        d = d.setdefault(k, {})
    d[ks[-1]] = v


class PgStore:
    def history(self, pet_id, start, end):
        rows = q("""SELECT * FROM events WHERE pet_id=%s AND status='confirmed'
                    AND occurred_start BETWEEN %s AND %s ORDER BY occurred_start""", (pet_id, start, end))
        return [_row(r) for r in rows]

    def get_event(self, event_id):
        return _row(q("SELECT * FROM events WHERE event_id=%s", (event_id,), one=True))

    def create_event(self, pet_id, f, message_id, quote):
        eid = "ev_" + uuid.uuid4().hex[:10]
        with tx() as c:
            c.execute("""INSERT INTO events(event_id, pet_id, event_type, occurred_start, occurred_end, time_certainty,
                         time_text, attributes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                      (eid, pet_id, f["event_type"], f["occurred_start"], f.get("occurred_end"),
                       f.get("time_certainty") or "approx", f.get("time_text"), J(f.get("attributes", {}))))
            snap = {**f, "event_id": eid, "version": 1}
            c.execute("""INSERT INTO event_versions(event_id, version, snapshot, change_type, source_message_id, changed_by)
                         VALUES (%s,1,%s,'create',%s,(SELECT user_id FROM messages WHERE message_id=%s))""",
                      (eid, J(snap), message_id, message_id))
            c.execute("INSERT INTO event_evidence VALUES (%s,%s,'new',%s) ON CONFLICT DO NOTHING", (eid, message_id, quote))
        return eid

    def update_event(self, event_id, changes, change_type, message_id, quote, uncertain=None):
        with tx() as c:
            e = _row(c.execute("SELECT * FROM events WHERE event_id=%s FOR UPDATE", (event_id,)).fetchone())
            new = copy.deepcopy(e)
            for path, (_, val) in changes.items():
                _setp(new, path, val)
            new["version"] = e["version"] + 1
            unc = sorted(set(e.get("uncertain_fields") or []) | set(uncertain or []))
            c.execute("""UPDATE events SET occurred_start=%s, occurred_end=%s, time_text=%s, attributes=%s,
                         uncertain_fields=%s, current_version=%s, updated_at=now() WHERE event_id=%s""",
                      (new["occurred_start"], new.get("occurred_end"), new.get("time_text"), J(new["attributes"]),
                       unc, new["version"], event_id))
            c.execute("""INSERT INTO event_versions(event_id, version, snapshot, change_type, changed_fields, source_message_id,
                         changed_by) VALUES (%s,%s,%s,%s,%s,%s,(SELECT user_id FROM messages WHERE message_id=%s))""",
                      (event_id, new["version"], J({**new, "uncertain_fields": unc}), change_type, list(changes), message_id,
                       message_id))
            rel = change_type if change_type in ("supplement", "correction") else "conflict"
            c.execute("INSERT INTO event_evidence VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", (event_id, message_id, rel, quote))

    def add_evidence(self, event_id, message_id, relation, quote):
        q("INSERT INTO event_evidence VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING", (event_id, message_id, relation, quote))

    def add_pending(self, message_id, kind, decision, target, candidate, question, options):
        # pet_id comes from the note; target_version pins the event version the proposal was made against
        r = q("""INSERT INTO pending_actions(message_id, kind, decision, target_event_id, candidate, question, options,
                     pet_id, target_version)
                 SELECT %s,%s,%s,%s,%s,%s,%s, m.pet_id, (SELECT current_version FROM events WHERE event_id=%s)
                 FROM messages m WHERE m.message_id=%s RETURNING pending_id""",
              (message_id, kind, decision, target, J(candidate), question, J(options), target, message_id), one=True)
        return r["pending_id"]

    def open_pending_for(self, message_id):
        return q("SELECT * FROM pending_actions WHERE message_id=%s AND state='open' ORDER BY pending_id", (message_id,))

    def get_pending(self, pending_id):
        return q("SELECT * FROM pending_actions WHERE pending_id=%s", (pending_id,), one=True)

    def close_pending(self, pending_id, resolution):
        q("UPDATE pending_actions SET state='resolved', resolution=%s, resolved_at=now() WHERE pending_id=%s",
          (J(resolution), pending_id))

    def baseline(self, pet_id, m_type, before):
        return q("""SELECT value, unit, measured_on FROM baseline_measurements WHERE pet_id=%s AND m_type=%s
                    AND measured_on <= %s ORDER BY measured_on DESC LIMIT 1""", (pet_id, m_type, before.date()), one=True)

    def conditions(self, pet_id):
        r = q("SELECT conditions FROM pets WHERE pet_id=%s", (pet_id,), one=True)
        return (r or {}).get("conditions") or []

    def events_of_type(self, pet_id, event_type, since):
        rows = q("""SELECT * FROM events WHERE pet_id=%s AND event_type=%s AND status='confirmed'
                    AND occurred_start >= %s ORDER BY occurred_start""", (pet_id, event_type, since))
        return [_row(r) for r in rows]
