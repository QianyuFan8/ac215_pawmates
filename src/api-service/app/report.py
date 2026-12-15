"""Path 1, 8A-9A: evidence-linked visit report -> Markdown preview + PDF.

Every statement carries message ids [m01]. PDF goes to gs://GCS_BUCKET_FILES/pets/{pet}/reports/.
Summary = one sentence the code writes (the pet's name and sex, the observation period, how many events of each
type) + with an LLM configured, a short paragraph on trends that does not repeat the itemized list. Every LLM sentence
must cite a message id that exists, or it is dropped (citation check), so the report never contains claims that cannot
be traced to a caregiver message. The counts never pass through the LLM. REPORT_SUMMARY=counts turns the paragraph off.
Event types, section headings and labels come from the pet's condition packs (app/conditions).
"""
import io
import logging
import re
import uuid
from datetime import date, datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import conditions, config, llm, obs, photos, storage
from .agent.timeparse import when_text
from .db import J, q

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
    # reporters: the caregivers whose notes support the event (corroboration across caregivers is worth showing)
    events = q("""SELECT e.*, array_agg(ev.message_id ORDER BY ev.message_id) AS msgs,
                         array_agg(DISTINCT u.display_name) FILTER (WHERE ev.relation <> 'conflict') AS reporters,
                         array_agg(DISTINCT u.display_name) AS voices
                  FROM events e JOIN event_evidence ev USING (event_id)
                       JOIN messages m ON m.message_id = ev.message_id JOIN users u ON u.user_id = m.user_id
                  WHERE e.pet_id=%s AND e.status='confirmed'
                    AND (e.occurred_start AT TIME ZONE %s)::date BETWEEN %s AND %s
                  GROUP BY e.event_id ORDER BY e.occurred_start""", (pet_id, config.TZ.key, start, end))
    pending = q("""SELECT p.* FROM pending_actions p JOIN messages m USING (message_id)
                   WHERE m.pet_id=%s AND p.state='open'""", (pet_id,))
    # the notes behind every [m..] marker, so the exported PDF carries its own evidence
    cited = sorted({m for e in events for m in e["msgs"]} | {p["message_id"] for p in pending})
    messages = q("""SELECT m.message_id, m.submitted_at, m.modality, m.transcript, m.asr_confidence,
                           u.display_name AS author, c.relation
                    FROM messages m JOIN users u ON u.user_id = m.user_id
                         LEFT JOIN pet_caregivers c ON c.pet_id = m.pet_id AND c.user_id = m.user_id
                    WHERE m.message_id = ANY(%s) ORDER BY m.submitted_at""", (cited,)) if cited else []
    # photos sent with those notes: shown under the observations they support, embedded in the PDF's Evidence
    return {"pet": pet, "events": events, "pending": pending, "messages": messages, "start": start, "end": end,
            "photos": photos.by_message(cited)}


def _pending_text(p: dict) -> str:
    """What an open pending item is waiting on, in words.

    Only a `clarify` item carries a question. A `confirm` item is a candidate observation waiting for a caregiver to
    confirm it, and a `conflict` item is one that disagrees with an earlier record; neither has a question (the column
    is NULL), and formatting it directly printed "Unresolved: None". Every open item is still listed - this only
    says accurately what each one is."""
    if p.get("question"):
        return p["question"]
    cand = p.get("candidate") or {}
    et = cand.get("event_type")
    what = conditions.section(et) if et else "An observation"
    # a candidate is often partial (that is why it waits): leave out what is unknown rather than print "None"
    known = {k: v for k, v in (cand.get("attributes") or {}).items() if v is not None}
    details = _fmt_attrs(et, known) if et and known else ""
    what += f" ({details})" if details and "None" not in details else ""
    if p.get("kind") == "conflict":
        return f"{what} disagrees with an earlier record and needs a decision"
    return f"{what} is waiting for a caregiver to confirm it"


def _names(names: list[str]) -> str:
    names = sorted(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def facts_markdown(d: dict) -> tuple[str, dict]:
    lines, evidence = [], {}
    by_type: dict[str, list] = {}
    for e in d["events"]:
        by_type.setdefault(e["event_type"], []).append(e)
    lines.append("### Confirmed observations")
    for et, evs in by_type.items():
        lines.append(f"**{conditions.section(et)}** ({len(evs)})")
        for e in evs:
            cite = "".join(f"[{m}]" for m in e["msgs"])
            when = when_text(e["occurred_start"], e["occurred_end"], e["time_certainty"], config.TZ)
            s = f"- {when}: {_fmt_attrs(et, e['attributes'])} {cite}"
            if e["current_version"] > 1:
                s += f" _(revised {e['current_version'] - 1}x)_"
            if len(e.get("reporters") or []) > 1:
                s += f" _(reported by {_names(e['reporters'])})_"
            n_photos = sum(len(d.get("photos", {}).get(m, [])) for m in e["msgs"])
            if n_photos:
                s += f" _({n_photos} photo{'' if n_photos == 1 else 's'})_"
            lines.append(s)
            evidence[e["event_id"]] = e["msgs"]
    unc = [e for e in d["events"] if e.get("uncertain_fields")] + []
    lines.append("\n### Uncertainties")
    if not unc and not d["pending"]:
        lines.append("- None recorded.")
    for e in unc:
        lines.append(f"- {conditions.section(e['event_type'])} on {e['occurred_start'].astimezone(config.TZ):%b %-d}: "
                     f"{', '.join(f.split('.')[-1].replace('_', ' ') for f in e['uncertain_fields'])} is uncertain "
                     f"(conflicting reports{' from ' + _names(e['voices']) if len(e.get('voices') or []) > 1 else ''}). "
                     f"{''.join(f'[{m}]' for m in e['msgs'])}")
    for e in d["events"]:
        if e["time_certainty"] in ("window", "part_of_day", "day") and e["event_type"] in ("vomiting",):
            lines.append(f"- Exact time of {e['event_type']} on {e['occurred_start'].astimezone(config.TZ):%b %-d} is not known "
                         f"(caregiver said \"{e['time_text']}\"). {''.join(f'[{m}]' for m in e['msgs'])}")
    for p in d["pending"]:
        lines.append(f"- Unresolved: {_pending_text(p)} [{p['message_id']}]")
    return "\n".join(lines), evidence


SYS = """You add a short paragraph to a pre-visit report for a veterinarian, from caregiver observations of a pet.
The report already shows a sentence with the counts and, below your paragraph, every observation itemized with its
time and details, then a list of uncertainties. Do not repeat those: no single-event details (exact times, amounts,
contents, readings) and no restating of the uncertainties. Instead describe the PATTERN over the observation period:
when observations clustered, what improved or worsened over time, and which changes happened around the same time.
The first line gives the pet's profile: refer to the pet by its name, with pronouns that match its sex.
Describe what was RECORDED, never the pet's health on days without records: a day with no notes is a day nobody wrote
anything down, not a day without symptoms. Write "no vomiting was recorded before Dec 12", never "she had no vomiting" or
"she went without symptoms".
Use ONLY the facts given. Every sentence must cite the bracketed message ids that support it, placed before the final
period, e.g. "Mimi's vomiting was reported only in the first two days [m01][m05]." Plain sentences only: no Markdown,
no bullet lists, no counts (the report already has them). Do not diagnose, interpret lab values, or recommend
treatment. 2-4 sentences."""

CITE = r"\[(m[\w-]+)\]"
CITE_RUN = r"(?:\[m[\w-]+\])+"          # adjacent markers: [msg_a][msg_b]


def citation_order(md: str, messages: list[dict]) -> list[str]:
    """The report's citation numbers, as a list: note N is order[N - 1].

    A caregiver note gets the next number the first time the report cites it, reading top to bottom (summary,
    observations, uncertainties); notes in the evidence that the text never cites follow, in the order written.
    Only this report's own notes are numbered - an id that is not among its messages never gets a number, so a
    citation cannot point at evidence the report does not carry. The API returns this list (`citations`) and the
    PDF is rendered from it, so the in-app report and the PDF always agree."""
    known = [m["message_id"] for m in messages]
    known_set, order = set(known), []
    for mid in re.findall(CITE, md):
        if mid in known_set and mid not in order:
            order.append(mid)
    return order + [m for m in known if m not in order]


def number_citations(text: str, order: list[str], link: bool = False) -> str:
    """[msg_a][msg_b] -> [1, 2]. One bracket per run of adjacent markers, each note once, in ascending order.
    An id outside `order` is dropped rather than shown raw or given a number; a run left empty disappears.
    link=True makes each number a jump to its entry in the PDF's Evidence section (ReportLab markup)."""
    num = {m: i + 1 for i, m in enumerate(order)}

    def run(mt: re.Match) -> str:
        ns = sorted({num[i] for i in re.findall(CITE, mt.group(0)) if i in num})
        if not ns:
            return ""
        if link:
            return "[" + ", ".join(f'<link href="#{order[n - 1]}" color="#2a7f62">{n}</link>' for n in ns) + "]"
        return "[" + ", ".join(str(n) for n in ns) + "]"

    out = re.sub(CITE_RUN, run, text)
    return re.sub(r"[ \t]+([.,;:!?])", r"\1", out) if out != text else out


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


def _sex_text(sex: str) -> str:
    """'female (spayed)' -> 'spayed female'; anything else is kept as written, lower-cased."""
    s = sex.strip().lower()
    for word in ("spayed", "neutered", "intact"):
        if f"({word})" in s:
            return f"{word} {s.replace(f'({word})', '').strip()}"
    return s


def period_text(start: date, end: date) -> str:
    """'over 11 days (Sep 21 – Oct 1)'; both days count."""
    days = (end - start).days + 1
    return f"over {days} day{'' if days == 1 else 's'} ({start:%b %-d} – {end:%b %-d})"


def count_summary(d: dict, start: date, end: date) -> str:
    """The sentence the code writes: who the pet is, the period, and how many events of each type actually appear,
    e.g. 'Mimi, a spayed female cat, had 2 vomiting episodes and 1 sub-Q fluid session logged over 11 days (...)'.
    Any type counts, including ones no pack defines; the pet's pack order decides the order."""
    pet = d["pet"]
    who = pet["name"]
    if pet.get("sex"):
        sex = _sex_text(pet["sex"])
        who += f", {'an' if sex[:1] in 'aeiou' else 'a'} {sex} {pet.get('species') or 'pet'},"
    counts: dict[str, int] = {}
    for e in d["events"]:
        counts[e["event_type"]] = counts.get(e["event_type"], 0) + 1
    order = {t["type"]: t["priority"] for t in conditions.event_types(pet.get("conditions"))}
    parts = [conditions.label(et, n) for et, n in sorted(counts.items(), key=lambda kv: (order.get(kv[0], 1000), kv[0]))]
    if not parts:
        return f"{who.rstrip(',')} had no observations logged {period_text(start, end)}."
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" and {parts[-1]}"
    return f"{who} had {listed} logged {period_text(start, end)}."


def trend_paragraph(d: dict, facts: str, valid: set[str], start: date, end: date) -> str:
    """The LLM's paragraph on patterns over the period ("" without an LLM, on any error, or if no sentence
    survives the citation check)."""
    if config.REPORT_SUMMARY == "counts" or not llm.available():
        return ""
    try:
        prompt = f"{pet_profile(d['pet'], end)}\nObservation period: {period_text(start, end)}\n\n{facts}"
        return _check_citations(llm.chat_text(SYS, prompt), valid)
    except Exception as e:   # the report still has the count sentences
        obs.event("llm_fallback", logging.WARNING, component="report_summary", error=f"{type(e).__name__}: {str(e)[:200]}")
        return ""


def build(pet_id: str, start: date, end: date) -> dict:
    d = collect(pet_id, start, end)
    facts, evidence = facts_markdown(d)
    valid = {m for ms in evidence.values() for m in ms} | {p["message_id"] for p in d["pending"]}
    trend = trend_paragraph(d, facts, valid, start, end)
    summary = count_summary(d, start, end) + (f"\n\n{trend}" if trend else " See itemized evidence below.")
    md = (f"# Visit report: {d['pet']['name']}\n{start:%b %-d} - {end:%b %-d, %Y} - generated {datetime.now(config.TZ):%Y-%m-%d %H:%M}\n\n"
          f"## Summary\n{summary}\n\n{facts}\n\n_Caregiver-reported observations; not a diagnosis. "
          f"Numbers in brackets refer to the caregiver notes behind each line._")
    rid = "rp_" + uuid.uuid4().hex[:8]
    # the markdown keeps the internal ids (the evidence links need them); `citations` numbers them, once
    order = citation_order(md, d["messages"])
    pdf = render_pdf(md, d["messages"], d["photos"], order)
    photo_ids = {m: [p["image_id"] for p in ps] for m, ps in d["photos"].items()}
    key = f"reports/pets/{pet_id}/{rid}.pdf"
    storage.put_bytes(config.GCS_BUCKET_FILES, key, pdf, "application/pdf")
    q("""INSERT INTO reports(report_id, pet_id, period_start, period_end, summary_md, evidence_map, pdf_bucket, pdf_key)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (rid, pet_id, start, end, md,
                                                J({**evidence, "_photos": photo_ids, "_citations": order}), config.GCS_BUCKET_FILES, key))
    return {"report_id": rid, "markdown": md, "evidence": evidence, "photos": photo_ids, "pdf_key": key,
            "citations": order}


def _xml_escape(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def evidence_markdown(messages: list[dict], photos_by_msg: dict | None = None, order: list[str] | None = None) -> str:
    """An appendix carrying the note behind every citation, numbered as the report cites them.

    The PDF leaves the app - it goes to a vet, by email or on paper - so a citation that only works
    inside BetterPaws is not evidence. Each entry is a named destination its numbers jump to."""
    if not messages:
        return ""
    order = order or [m["message_id"] for m in messages]
    pos = {mid: i for i, mid in enumerate(order)}
    lines = ["", "## Evidence", "", "_The caregiver notes behind the numbered citations above._", ""]
    for m in sorted((m for m in messages if m["message_id"] in pos), key=lambda m: pos[m["message_id"]]):
        kind = "voice note" if m["modality"] == "audio" else "typed note"
        conf = f", ASR confidence {float(m['asr_confidence']):.2f}" if m.get("asr_confidence") else ""
        who = f"{m['author']}{' (' + m['relation'] + ')' if m.get('relation') and m['relation'] != 'owner' else ''} - " \
            if m.get("author") else ""
        lines.append(f"ANCHOR:{m['message_id']}|{pos[m['message_id']] + 1}|{who}{m['submitted_at'].astimezone(config.TZ):%a %-d %b, %-I:%M %p} "
                     f"- {kind}{conf}")
        lines.append(f'> {(m["transcript"] or "(no transcript)").strip()}')
        if (photos_by_msg or {}).get(m["message_id"]):
            lines.append(f"PHOTOS:{m['message_id']}")
        lines.append("")
    return "\n".join(lines)


PHOTO_W = 2.1 * inch


def _photo_cell(p: dict, style):
    """One photo with its time under it; the thumbnail (400 px) is sharp enough at this size and keeps the PDF small.
    A photo that cannot be read becomes a note, never a failed report."""
    when = p.get("captured_at") or p.get("uploaded_at")
    label = f"{'taken' if p.get('captured_at') else 'sent'} {when.astimezone(config.TZ):%a %-d %b, %-I:%M %p}" if when else ""
    try:
        data = storage.get_bytes(p["bucket"], p["thumb_key"])
        w, h = p.get("width") or 4, p.get("height") or 3
        img = Image(io.BytesIO(data), width=PHOTO_W, height=PHOTO_W * h / w)
    except Exception as e:
        obs.event("report_photo_missing", logging.WARNING, image_id=p.get("image_id"), error=type(e).__name__)
        return [Paragraph("(photo unavailable)", style)]
    return [img, Paragraph(label, style)]


def _photo_row(ps: list[dict], style) -> Table:
    t = Table([[_photo_cell(p, style) for p in ps[i:i + 3]] for i in range(0, len(ps), 3)],
              colWidths=[PHOTO_W + 8] * min(3, len(ps)), hAlign="LEFT")
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def render_pdf(md: str, messages: list[dict] | None = None, photos_by_msg: dict | None = None,
               order: list[str] | None = None) -> bytes:
    ss = getSampleStyleSheet()
    quote = ParagraphStyle("quote", parent=ss["Normal"], leftIndent=14, textColor=colors.HexColor("#333333"),
                           spaceBefore=2, spaceAfter=8, fontName="Helvetica-Oblique")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch, topMargin=0.7 * inch,
                            title="Visit report", author="BetterPaws")
    flow = []
    caption = ParagraphStyle("caption", parent=ss["Normal"], fontSize=7, textColor=colors.HexColor("#6b7b75"))
    order = order if order is not None else citation_order(md, messages or [])
    for line in (md + evidence_markdown(messages or [], photos_by_msg, order)).splitlines():
        if not line.strip():
            flow.append(Spacer(1, 6)); continue
        html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        html = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<i>\1</i>", html)   # not the _ inside ids like [msg_80292e28]
        # [1, 2]: each number jumps to its entry in the Evidence appendix, inside the PDF, with no server needed
        html = number_citations(html, order, link=True)
        if line.startswith("PHOTOS:"):
            flow.append(_photo_row((photos_by_msg or {}).get(line[len("PHOTOS:"):], []), caption))
            continue
        if line.startswith("ANCHOR:"):
            mid, n, label = line[len("ANCHOR:"):].split("|", 2)
            flow.append(Paragraph(f'<a name="{mid}"/><b>[{n}]</b> <font size="8" color="#6b7b75">'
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
