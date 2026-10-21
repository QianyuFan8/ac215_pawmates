"""Path 1, 8A-9A: evidence-linked visit report -> Markdown preview + PDF.

Every statement carries message ids [m01]. PDF goes to gs://GCS_BUCKET_FILES/pets/{pet}/reports/. If an LLM is configured it rewrites the facts into
prose; any sentence without a valid citation is dropped (citation check), so the report never
contains claims that cannot be traced to a caregiver message.
"""
import io
import re
import uuid
from datetime import date, datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from . import config, llm, storage
from .agent.timeparse import when_text
from .db import J, q

LABEL = {"vomiting": "Vomiting", "appetite": "Appetite", "urination": "Urination", "water_intake": "Water intake",
         "weight": "Weight", "fluid_therapy": "Sub-Q fluids", "medication": "Medication", "stool": "Stool", "behavior": "Behavior"}


def _fmt_attrs(et, a):
    if et == "vomiting":
        return ", ".join(x for x in [a.get("content"), f"amount {a['amount']}" if a.get("amount") else None, a.get("context")] if x)
    if et == "appetite":
        # only what was reported: a trend-only note ("appetite is better") must not become "ate ~0%"
        parts = []
        if a.get("fraction_eaten") is not None:
            parts.append(f"ate ~{round(a['fraction_eaten'] * 100)}%" + (f" ({a['meal']})" if a.get("meal") else ""))
        elif a.get("meal"):
            parts.append(a["meal"])
        if a.get("trend"):
            parts.append(f"trend {a['trend']}")
        return "; ".join(parts) or "appetite noted"
    if et == "urination":
        return f"{a.get('clump_count', '?')} {a.get('clump_size', '')} clumps; {a.get('trend', '')}".strip("; ")
    if et == "water_intake":
        alt = a.get("amount_bowls_alternatives")
        amt = f"{alt[0]} or {alt[1]} bowls (reports disagree)" if alt else f"~{a.get('amount_bowls', '?')} bowls"
        return f"{amt}; {a.get('trend', '')}".strip("; ")
    if et == "weight":
        s = f"{a.get('value')} {a.get('unit', 'lb')} ({a.get('method', 'scale')})"
        if a.get("compared_to"):
            c = a["compared_to"]
            s += f"; {a['change_lb']:+} lb ({a['change_pct']:+}%) vs {c['value']} {c['unit']} on {c['date']}"
        return s
    if et == "fluid_therapy":
        return f"{a.get('volume_ml', '?')} mL {a.get('route', '')}; tolerance {a.get('tolerance', 'n/a')}"
    return ", ".join(f"{k}: {v}" for k, v in a.items())


def collect(pet_id: str, start: date, end: date) -> dict:
    pet = q("SELECT * FROM pets WHERE pet_id=%s", (pet_id,), one=True)
    # the dates are the caregiver's calendar days: a bare ::date would cut at UTC midnight (8 PM in New York)
    events = q("""SELECT e.*, array_agg(ev.message_id ORDER BY ev.message_id) AS msgs
                  FROM events e JOIN event_evidence ev USING (event_id)
                  WHERE e.pet_id=%s AND e.status='confirmed'
                    AND (e.occurred_start AT TIME ZONE %s)::date BETWEEN %s AND %s
                  GROUP BY e.event_id ORDER BY e.occurred_start""", (pet_id, config.TZ.key, start, end))
    pending = q("""SELECT p.* FROM pending_actions p JOIN messages m USING (message_id)
                   WHERE m.pet_id=%s AND p.state='open'""", (pet_id,))
    # the notes behind every [m..] marker, so the exported PDF carries its own evidence
    cited = sorted({m for e in events for m in e["msgs"]} | {p["message_id"] for p in pending})
    messages = q("""SELECT message_id, submitted_at, modality, transcript, asr_confidence
                    FROM messages WHERE message_id = ANY(%s) ORDER BY submitted_at""", (cited,)) if cited else []
    return {"pet": pet, "events": events, "pending": pending, "messages": messages, "start": start, "end": end}


def facts_markdown(d: dict) -> tuple[str, dict]:
    lines, evidence = [], {}
    by_type: dict[str, list] = {}
    for e in d["events"]:
        by_type.setdefault(e["event_type"], []).append(e)
    lines.append("### Confirmed observations")
    for et, evs in by_type.items():
        lines.append(f"**{LABEL.get(et, et)}** ({len(evs)})")
        for e in evs:
            cite = "".join(f"[{m}]" for m in e["msgs"])
            when = when_text(e["occurred_start"], e["occurred_end"], e["time_certainty"], config.TZ)
            s = f"- {when}: {_fmt_attrs(et, e['attributes'])} {cite}"
            if e["current_version"] > 1:
                s += f" _(revised {e['current_version'] - 1}x)_"
            lines.append(s)
            evidence[e["event_id"]] = e["msgs"]
    unc = [e for e in d["events"] if e.get("uncertain_fields")] + []
    lines.append("\n### Uncertainties")
    if not unc and not d["pending"]:
        lines.append("- None recorded.")
    for e in unc:
        lines.append(f"- {LABEL.get(e['event_type'])} on {e['occurred_start'].astimezone(config.TZ):%b %-d}: "
                     f"{', '.join(f.split('.')[-1].replace('_', ' ') for f in e['uncertain_fields'])} is uncertain "
                     f"(conflicting reports). {''.join(f'[{m}]' for m in e['msgs'])}")
    for e in d["events"]:
        if e["time_certainty"] in ("window", "part_of_day", "day") and e["event_type"] in ("vomiting",):
            lines.append(f"- Exact time of {e['event_type']} on {e['occurred_start'].astimezone(config.TZ):%b %-d} is not known "
                         f"(caregiver said \"{e['time_text']}\"). {''.join(f'[{m}]' for m in e['msgs'])}")
    for p in d["pending"]:
        lines.append(f"- Unresolved: {p['question']} [{p['message_id']}]")
    return "\n".join(lines), evidence


SYS = """You write a concise pre-visit summary for a veterinarian from caregiver observations of a pet.
The first line gives the pet's profile: refer to the pet by its name (not "the cat"), with pronouns that match its sex.
Use ONLY the facts given. Every sentence must cite the bracketed message ids that support it, placed before the
final period, e.g. "Mimi vomited twice [m01][m03]." Plain sentences only: no Markdown, no bullet lists.
Do not diagnose, interpret lab values, or recommend treatment. Keep uncertainties explicit. 4-7 sentences."""

CITE = r"\[(m[\w-]+)\]"


def pet_profile(pet: dict, on: date) -> str:
    """One line naming the pet for the summary prompt. Diagnoses are left out on purpose, so the model
    does not tie observations to a condition (the prompt forbids diagnosis)."""
    parts = [pet.get("breed"), pet.get("species") or "pet"]
    desc = " ".join(p for p in parts if p)
    if pet.get("sex"):
        desc += f", {pet['sex']}"
    bd = pet.get("birth_date")
    if bd:
        years = on.year - bd.year - ((on.month, on.day) < (bd.month, bd.day))
        desc += f", {years} years old"
    return f"Pet: {pet['name']} ({desc})"


def _check_citations(text: str, valid: set[str]) -> str:
    """Keep only sentences that have words and cite ids that all exist; returns "" if nothing survives."""
    # ids written after the period belong to the sentence before it: "text. [m01][m03]" -> "text [m01][m03]."
    text = re.sub(r"([.!?])\s*((?:\[m[\w-]+\])+)", r" \2\1", text)
    keep = []
    for s in re.split(r"(?<=[.!?\]])\s+", text.strip()):
        ids = set(re.findall(CITE, s))
        if ids and ids <= valid and re.sub(CITE, "", s).strip(" .!?"):
            keep.append(s)
    return " ".join(keep)


def build(pet_id: str, start: date, end: date) -> dict:
    d = collect(pet_id, start, end)
    facts, evidence = facts_markdown(d)
    valid = {m for ms in evidence.values() for m in ms} | {p["message_id"] for p in d["pending"]}
    summary = ""
    if llm.available():
        try:
            summary = _check_citations(llm.chat_text(SYS, f"{pet_profile(d['pet'], end)}\n\n{facts}"), valid)
        except Exception:
            summary = ""
    if not summary:
        n = {et: sum(1 for e in d["events"] if e["event_type"] == et) for et in LABEL}
        summary = (f"{d['pet']['name']} had {n['vomiting']} vomiting episode(s), {n['appetite']} appetite note(s), "
                   f"{n['water_intake']} water-intake note(s) and {n['fluid_therapy']} sub-Q fluid session(s) logged "
                   f"between {start:%b %-d} and {end:%b %-d}. See itemized evidence below.")
    md = (f"# Visit report: {d['pet']['name']}\n{start:%b %-d} - {end:%b %-d, %Y} - generated {datetime.now(config.TZ):%Y-%m-%d %H:%M}\n\n"
          f"## Summary\n{summary}\n\n{facts}\n\n_Caregiver-reported observations; not a diagnosis. "
          f"Bracketed ids link to the original voice notes._")
    rid = "rp_" + uuid.uuid4().hex[:8]
    pdf = render_pdf(md, d["messages"])
    key = f"reports/pets/{pet_id}/{rid}.pdf"
    storage.put_bytes(config.GCS_BUCKET_FILES, key, pdf, "application/pdf")
    q("""INSERT INTO reports(report_id, pet_id, period_start, period_end, summary_md, evidence_map, pdf_bucket, pdf_key)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (rid, pet_id, start, end, md, J(evidence), config.GCS_BUCKET_FILES, key))
    return {"report_id": rid, "markdown": md, "evidence": evidence, "pdf_key": key}


def _xml_escape(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def evidence_markdown(messages: list[dict]) -> str:
    """An appendix carrying the note behind every [m..] marker.

    The PDF leaves the app - it goes to a vet, by email or on paper - so a citation that only works
    inside BetterPaws is not evidence. Each entry is a named destination the markers jump to."""
    if not messages:
        return ""
    lines = ["", "## Evidence", "", "_The caregiver notes behind the citations above. "
             "Each heading is the target of its [id] marker._", ""]
    for m in messages:
        kind = "voice note" if m["modality"] == "audio" else "typed note"
        conf = f", ASR confidence {float(m['asr_confidence']):.2f}" if m.get("asr_confidence") else ""
        lines.append(f"ANCHOR:{m['message_id']}|{m['submitted_at'].astimezone(config.TZ):%a %-d %b, %-I:%M %p} "
                     f"- {kind}{conf}")
        lines.append(f'> {(m["transcript"] or "(no transcript)").strip()}')
        lines.append("")
    return "\n".join(lines)


def render_pdf(md: str, messages: list[dict] | None = None) -> bytes:
    ss = getSampleStyleSheet()
    quote = ParagraphStyle("quote", parent=ss["Normal"], leftIndent=14, textColor=colors.HexColor("#333333"),
                           spaceBefore=2, spaceAfter=8, fontName="Helvetica-Oblique")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch, topMargin=0.7 * inch,
                            title="Visit report", author="BetterPaws")
    flow = []
    for line in (md + evidence_markdown(messages or [])).splitlines():
        if not line.strip():
            flow.append(Spacer(1, 6)); continue
        html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        html = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<i>\1</i>", html)   # not the _ inside ids like [msg_80292e28]
        # [m01] jumps to the matching entry in the Evidence appendix, inside the PDF, with no server needed
        html = re.sub(r"\[(m[\w-]+)\]",
                      r'<link href="#\1" color="#2a7f62"><font size="8">[\1]</font></link>', html)
        if line.startswith("ANCHOR:"):
            mid, _, label = line[len("ANCHOR:"):].partition("|")
            flow.append(Paragraph(f'<a name="{mid}"/><b>[{mid}]</b> <font size="8" color="#6b7b75">'
                                  f'{_xml_escape(label)}</font>', ss["Normal"]))
            continue
        if line.startswith("> "):
            flow.append(Paragraph(_xml_escape(line[2:]), quote))
            continue
        if line.startswith("# "):
            flow.append(Paragraph(html[2:], ss["Title"]))
        elif line.startswith("## "):
            flow.append(Paragraph(html[3:], ss["Heading2"]))
        elif line.startswith("### "):
            flow.append(Paragraph(html[4:], ss["Heading3"]))
        elif line.startswith("- "):
            flow.append(Paragraph(html[2:], ss["Normal"], bulletText="•"))
        else:
            flow.append(Paragraph(html, ss["Normal"]))
    doc.build(flow)
    return buf.getvalue()
