// BetterPaws - the frontend's pure helpers: text in, text out, no DOM, no network.
// Loaded before app.js as a classic browser script (window.BP) and required by the Node unit tests
// (tests/unit/lib.test.js, `npm run test:unit`), so the same code runs in both places.
const BP = (() => {
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
  // every server value goes through this before it becomes HTML
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ESC[c]);

  const fmt = (iso) => {
    const d = new Date(iso);
    return isNaN(d) ? "unknown time"
      : d.toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  };

  // ---------- errors ----------
  // A failed response becomes one readable line: "503 - <detail>", FastAPI's {"detail": ...} unwrapped, at most 200 chars.
  const apiErrorMessage = (status, bodyText, includeStatus = true) => {
    let detail = bodyText;
    try { detail = JSON.parse(bodyText).detail ?? bodyText; } catch { /* not JSON */ }
    const message = String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 200);
    return includeStatus ? `${status} - ${message}` : message;
  };
  // fetch failures that would otherwise show as "AbortError" or "Failed to fetch"
  const networkErrorMessage = (name, timeoutMs) => {
    if (name === "AbortError") return `No answer after ${Math.round(timeoutMs / 1000)}s. The service may still be starting up.`;
    if (name === "TypeError") return "Cannot reach the server. Check that the api container is running.";
    return null;
  };
  const errBox = (e, retryId) => `<div class="err"><b>Something went wrong.</b>
  <div class="small">${esc(e.message)}</div>
  ${retryId ? `<div class="row"><button class="ghost" id="${retryId}">Try again</button></div>` : ""}</div>`;

  // ---------- roles ----------
  // The server checks the role on every request; the UI only hides what would fail.
  const RANK = { viewer: 1, editor: 2, owner: 3 };
  const canRole = (have, need) => !!have && (RANK[have] ?? 0) >= RANK[need];

  // ---------- rendering ----------
  // event attributes as tags; nested objects are left out
  const attrs = (a) => Object.entries(a || {}).filter(([, v]) => typeof v !== "object")
    .map(([k, v]) => `<span class="tag">${esc(k)}: ${esc(v)}</span>`).join("");

  // The model is asked for plain text; if it still sends bullets or bold, render them (after escaping).
  const answerHtml = (text) => esc(text)
    .replace(/^\s*[*-] (.*)$/gm, "&bull; $1")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\n/g, "<br>");

  const sourcesHtml = (citations) => (citations || []).map((c) =>
    `<div class="small">[${esc(c.n)}] <a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.title)}</a> - ${esc(c.publisher)}</div>`).join("");

  // ---------- report dates ----------
  // Keep a from/to range (YYYY-MM-DD strings) valid: nothing after `max` (today), from <= to.
  // `changed` is the field the user just edited; that one wins and the other one moves.
  const clampRange = ({ from, to, max }, changed) => {
    if (from > max) from = max;
    if (to > max) to = max;
    if (from && to && from > to) {
      if (changed === "to") from = to; else to = from;
    }
    return { from, to };
  };

  // A report's dates, checked before anything is sent: both set, in order (one day is fine), none in the future.
  // "" when the range is fine, else the message to show. Dates are YYYY-MM-DD, which sort as text.
  const reportRangeError = ({ from, to, max }) => {
    if (!from || !to) return "Pick both a start and an end date.";
    if (from > to) return "The start date must be on or before the end date.";
    if (max && to > max) return "The end date cannot be in the future.";
    return "";
  };
  // A saved report's period as a card title: "Sep 21 – Oct 1, 2026", "Dec 20, 2025 – Jan 5, 2026", "Oct 1, 2026"
  const reportPeriodLabel = (start, end) => {
    const d = (s) => new Date(`${String(s).slice(0, 10)}T12:00:00`);
    const a = d(start), b = d(end);
    if (isNaN(a) || isNaN(b)) return "";
    const md = { month: "short", day: "numeric" }, mdy = { ...md, year: "numeric" };
    if (String(start).slice(0, 10) === String(end).slice(0, 10)) return b.toLocaleDateString("en-US", mdy);
    const sameYear = a.getFullYear() === b.getFullYear();
    return `${a.toLocaleDateString("en-US", sameYear ? md : mdy)} – ${b.toLocaleDateString("en-US", mdy)}`;
  };

  // ---------- records calendar ----------
  // Months are 0-based as in Date. new Date(y, m + 1, 0) is the last day of month m, so leap years come for free.
  const daysInMonth = (year, month) => new Date(year, month + 1, 0).getDate();
  // The day to select after jumping to another month: the same day of the month, or the month's last day when it is
  // shorter (Jan 31 -> Feb 28, or Feb 29 in a leap year). Returns a local YYYY-MM-DD key.
  const monthJump = (dayKey, year, month) => {
    const day = Math.min(Number(String(dayKey || "").slice(8, 10)) || 1, daysInMonth(year, month));
    return `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  };
  // The year picker shows twelve years at a time, on fixed pages (2016-2027, 2028-2039 ...)
  const yearPageStart = (year) => Math.floor(year / 12) * 12;

  // ---------- people and pets ----------
  // "Rita Gomez" -> "RG", "alex" -> "A": a caregiver's avatar (caregivers have no photos)
  const initials = (name) => String(name ?? "").trim().split(/\s+/).filter(Boolean).slice(0, 2)
    .map((w) => w[0].toUpperCase()).join("") || "?";

  // A pet without a profile photo gets a generated avatar: its first letter on a colour picked from its id.
  // FNV-1a, so the same pet has the same colour on every device and after every reload; 8 palette slots
  // (--pet-0 .. --pet-7 in style.css, each readable with a white letter in light and dark mode).
  const PET_HUES = 8;
  const petHue = (id) => {
    let h = 0x811c9dc5;
    for (const ch of String(id ?? "")) { h ^= ch.codePointAt(0); h = Math.imul(h, 0x01000193) >>> 0; }
    return h % PET_HUES;
  };
  // "Mimi" -> "M", "  oliver" -> "O", "小白" -> "小", "🐱 Tom" -> "🐱", "" -> "?" (whole code points, never half an emoji)
  const petInitial = (name) => {
    const first = [...String(name ?? "").trim()][0];
    return first ? first.toLocaleUpperCase() : "?";
  };
  // the species badge on a generated avatar: an icon name the app has
  const speciesIcon = (species) => ({ cat: "cat", dog: "dog" })[String(species ?? "").toLowerCase()] || "paw";

  // photos sent with the notes an item cites, in citation order, each once: {m01: ["img_a"], m02: ["img_b"]}
  const photosFor = (mids, byMsg) => [...new Set((mids || []).flatMap((m) => (byMsg && byMsg[m]) || []))];
  // the report's "_(2 photos)_" note is redundant where the thumbnails are shown
  const isPhotoNote = (note) => /^\d+ photos?$/.test(String(note ?? "").trim());

  // whole years between a YYYY-MM-DD birth date and `now`; null when unknown
  const ageYears = (birth, now = new Date()) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(birth ?? ""));
    if (!m) return null;
    const [y, mo, d] = [+m[1], +m[2], +m[3]];
    let age = now.getFullYear() - y;
    if (now.getMonth() + 1 < mo || (now.getMonth() + 1 === mo && now.getDate() < d)) age -= 1;
    return age >= 0 ? age : null;
  };
  const ageText = (birth, now) => {
    const a = ageYears(birth, now);
    return a === null ? null : a === 0 ? "under 1 year" : `${a} year${a === 1 ? "" : "s"}`;
  };

  // "sub_q_fluids" -> "Sub q fluids"
  const humanize = (s) => { const t = String(s ?? "").replace(/[_.]+/g, " ").trim(); return t ? t[0].toUpperCase() + t.slice(1) : ""; };

  // ---------- demo caregivers ----------
  // Sign-in and Settings offer the same demo caregivers: one owner, one editor and one viewer.
  const DEMO_FEATURED = ["u_rita", "u_dan", "u_mia"];
  const featuredDemo = (users = []) => {
    const picked = DEMO_FEATURED.map((id) => users.find((u) => u.user_id === id)).filter(Boolean);
    return picked.length ? picked : users.slice(0, DEMO_FEATURED.length);
  };

  // ---------- newsletter ----------
  // The icon a news card falls back to when its publisher has no logo: what the headline is about.
  // Checked in this order, so "Cat adoption event" is an event and "Dog up for adoption" a dog.
  const NEWS_TOPICS = [
    ["calendar", /\b(event|fair|festival|fundraiser|clinic|walk|gala|open house|workshop|this (weekend|saturday|sunday))\b/i],
    ["cat", /\b(cats?|kittens?|feline)\b/i],
    ["dog", /\b(dogs?|pupp(y|ies)|canine)\b/i],
    ["heart", /\b(adopt|adoption|adoptable|foster)/i],
    ["home", /\b(shelter|rescue|humane society|spca|animal control)\b/i],
  ];
  const newsTopic = (title) => (NEWS_TOPICS.find(([, re]) => re.test(title || "")) || ["news"])[0];

  // At most three small tags per article: what kind of story (orange only for recalls and health alerts), whether
  // it matches the selected pet's condition (only when the API matched it), and where it applies.
  // "Pet news" says nothing, so it gets no tag.
  const NEWS_CATEGORY_TAG = { recall: "Recall", public_health: "Health alert", health_research: "Research", policy: "Policy",
    adoption_shelter: "Adoption", community_event: "Local event", veterinary_care: "Pet health", animal_welfare: "Animal welfare" };
  const ALERT_CATEGORIES = new Set(["recall", "public_health"]);
  // the pet's condition as the API names it (app/conditions/*.json "condition") -> a short tag
  const CONDITION_TAG = [[/chronic kidney/i, "CKD"], [/polycystic kidney/i, "PKD"], [/hypertension/i, "Hypertension"],
    [/hyperthyroid/i, "Hyperthyroid"], [/vomiting|bowel|constipation|megacolon|digestive/i, "Digestive"],
    [/urolith|bladder|urinary/i, "Urinary"], [/dental|periodont/i, "Dental"], [/arthritis/i, "Arthritis"], [/anemia/i, "Anemia"]];
  const conditionTag = (name) => {
    const n = String(name || "").replace(/\s*\(.*\)\s*$/, "").trim();
    if (!n) return "";
    const hit = CONDITION_TAG.find(([re]) => re.test(n));
    return `${hit ? hit[1] : n[0].toUpperCase() + n.slice(1)} relevant`;
  };
  const newsTags = (a, area = "") => {
    const tags = [];
    const cat = a.category in NEWS_CATEGORY_TAG ? NEWS_CATEGORY_TAG[a.category]
      : a.category ? "" : (a.category_label && a.category_label !== "Pet news" ? a.category_label : "");
    if (cat) tags.push({ label: cat, kind: ALERT_CATEGORIES.has(a.category) ? "alert" : "topic" });
    const rel = a.pet_match && /^Relevant to /.test(a.relevance_label || "") ? conditionTag(a.relevance_label.slice(12)) : "";
    if (rel) tags.push({ label: rel, kind: "topic" });
    // a local story is tagged with the searched city ("Boston, MA" -> "Boston"), never a venue or organisation name
    const geo = a.geography === "local" ? String(area || a.geo_label || "").split(",")[0].trim() : (a.geo_label || "").trim();
    if (geo) tags.push({ label: geo, kind: "geo" });
    return tags.slice(0, 3);
  };

  // ---------- saved records ----------
  // Field names the agent stores, as a caregiver would say them; anything else is humanized.
  const FACT_LABEL = { amount_bowls: "Bowls", basis: "Based on", fraction_eaten: "Ate", volume_ml: "Volume",
                       duration_min: "Duration", clump_count: "Clumps" };
  const factLabel = (k) => FACT_LABEL[k] || humanize(k);

  // Stored values as a caregiver would say them: 0.9 eaten -> "~90%", "breakfast+dinner" -> "breakfast and dinner".
  const signed = (n) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n);
  const factValue = (k, v) => {
    if (k === "fraction_eaten" && typeof v === "number") return `~${Math.round(v * 100)}%`;
    if (k === "meal") return String(v).split("+").join(" and ");
    if (k === "volume_ml") return `${v} mL`;
    if (k === "duration_min") return `${v} min`;
    if (typeof v === "boolean") return v ? "yes" : "no";
    return String(v);
  };

  // An event's details as {key, label, value, uncertain}. A field the caregivers marked uncertain shows every
  // value they reported ("2 or 1"): the stored value is only the first of them, and alone it reads as settled.
  // A reading and its unit are one fact ("9.1 lb"), and so are a change in lb and in % ("−0.5 lb (−5.2%)").
  const eventFacts = (e) => {
    const a = (e && e.attributes) || {}, unc = new Set((e && e.uncertain_fields) || []);
    const merged = new Set();
    const out = [];
    for (const [k, v] of Object.entries(a)) {
      if (v === null || typeof v === "object" || merged.has(k)) continue;
      const alt = a[`${k}_alternatives`], uncertain = unc.has(`attributes.${k}`);
      if (k === "value" && a.unit && !uncertain) {
        out.push({ key: k, label: e.event_type === "weight" ? "Weight" : "Reading", value: `${v} ${a.unit}`, uncertain });
        merged.add("unit");
      } else if (k === "unit" && a.value !== undefined && a.value !== null && !unc.has("attributes.value")) {
        continue;                                           // shown with the value
      } else if (k === "change_lb" && typeof v === "number") {
        const pct = typeof a.change_pct === "number" ? ` (${signed(a.change_pct)}%)` : "";
        out.push({ key: k, label: "Change", value: `${signed(v)} lb${pct}`, uncertain });
        merged.add("change_pct");
      } else {
        const value = uncertain && Array.isArray(alt) && alt.length
          ? [...new Set(alt.map((x) => factValue(k, x)))].join(" or ") : factValue(k, v);
        out.push({ key: k, label: factLabel(k), value, uncertain });
      }
    }
    return out;
  };

  // One sentence saying what is uncertain and why, or "" when nothing is.
  const uncertainNote = (e) => {
    const names = [...new Set(((e && e.uncertain_fields) || []).map((p) =>
      p.startsWith("attributes.") ? factLabel(p.slice("attributes.".length)).toLowerCase() : "the time"))];
    if (!names.length) return "";
    const what = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
    return `Reports disagree on ${what}. Both answers are kept, and the visit report shows both.`;
  };

  // When it happened, for a record already filed under its day: "" for a whole-day record, "~" when approximate,
  // the span for a window ("found this morning" covers 9 PM to 8 AM: one time would claim more than is known).
  const clock = (iso) => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  const eventTime = (e) => {
    if (!e || !e.occurred_start || e.time_certainty === "day") return "";
    if (e.time_certainty === "part_of_day" && e.time_text) return e.time_text;
    if (e.time_certainty === "window" && e.occurred_end) return `${clock(e.occurred_start)} \u2013 ${clock(e.occurred_end)}`;
    return e.time_certainty === "exact" ? clock(e.occurred_start) : `~${clock(e.occurred_start)}`;
  };

  // How a source note relates to the record, shown on its chip; a note that started the record needs no label.
  const EVIDENCE_LABEL = { conflict: "disagrees", correction: "correction", duplicate: "same report", clarification: "answer" };
  const evidenceLabel = (rel) => EVIDENCE_LABEL[rel] || "";

  // ---------- groups ----------
  // /api/groups/recommended explains a match with the shared tags; the mock shows one short reason
  const WHY = [
    [/^(ckd|kidney|renal_diet|subq_fluids|hyperthyroidism|diabetes|insulin|arthritis|medication|appetite|nutrition|weight)$/, "Condition match"],
    [/^(senior|end_of_life)$/, "Life-stage interest"],
    [/^(caregiver|support)$/, "Support preference"],
  ];
  const whyLabel = (tags) => {
    for (const [re, label] of WHY) if ((tags || []).some((t) => re.test(t))) return label;
    return (tags || []).length ? `Interest: ${humanize(tags[0])}` : "Suggested for you";
  };

  // ---------- visit report ----------
  // The API returns the report as Markdown (report.py facts_markdown) plus the PDF. The screen shows the same
  // facts as cards, so the Markdown is read back into sections here; anything unrecognised stays as plain text.
  const CITE_RE = /\[(m[\w-]+)\]/g;
  const citeIds = (s) => [...String(s ?? "").matchAll(CITE_RE)].map((m) => m[1]);
  const stripCites = (s) => String(s ?? "").replace(CITE_RE, "").replace(/\s+([.,;])/g, "$1").replace(/\s{2,}/g, " ").trim();
  // Visit reports number caregiver notes once per report. The server sends that numbering (`citations`, built by
  // report.py citation_order), and the summary, the observations, the preview and the PDF all read it, so a note
  // carries the same number everywhere. citeOrder applies the same rule to a report that arrives without the list.
  const citeOrder = (md) => [...new Set(citeIds(md))];
  // "[msg_a][msg_b]" -> "[1, 2]" with each number a link to its note; ids outside `order` are dropped, never shown
  const numberCites = (html, order) => String(html ?? "").replace(/(?:\[m[\w-]+\])+/g, (run) => {
    const ns = [...new Set(citeIds(run).map((id) => order.indexOf(id) + 1).filter((n) => n > 0))].sort((a, b) => a - b);
    return ns.length ? `[${ns.map((n) => `<a class="cite" href="#" data-mid="${order[n - 1]}">${n}</a>`).join(", ")}]` : "";
  });
  const notesOf = (s) => [...String(s ?? "").matchAll(/_\((.+?)\)_/g)].map((m) => m[1]);
  const stripNotes = (s) => String(s ?? "").replace(/_\((.+?)\)_/g, "").trim();

  const parseReport = (md) => {
    const out = { title: "", period: "", summary: "", groups: [], uncertainties: [], footer: "" };
    let sect = "head", group = null;
    for (const raw of String(md ?? "").split("\n")) {
      const line = raw.trim();
      if (!line) continue;
      if (line.startsWith("# ")) { out.title = line.slice(2); continue; }
      if (/^## summary/i.test(line)) { sect = "summary"; continue; }
      if (/^### confirmed/i.test(line)) { sect = "confirmed"; continue; }
      if (/^### uncertaint/i.test(line)) { sect = "unc"; continue; }
      if (/^_.*_$/.test(line) && !line.startsWith("_(")) { out.footer = line.replace(/^_|_$/g, ""); continue; }
      if (sect === "head") { out.period = out.period || line.split(" - generated")[0]; continue; }
      if (sect === "summary") { out.summary += (out.summary ? "\n\n" : "") + line; continue; }
      if (sect === "confirmed") {
        const g = /^\*\*(.+?)\*\*\s*(?:\((\d+)\))?$/.exec(line);
        if (g) { group = { section: g[1], count: g[2] ? +g[2] : null, items: [] }; out.groups.push(group); continue; }
        if (line.startsWith("- ")) {
          const body = line.slice(2), i = body.indexOf(": ");
          const when = i > 0 ? body.slice(0, i) : "", rest = i > 0 ? body.slice(i + 2) : body;
          if (!group) { group = { section: "Observations", count: null, items: [] }; out.groups.push(group); }
          group.items.push({ when, text: stripCites(stripNotes(rest)), mids: citeIds(rest), notes: notesOf(rest) });
        }
        continue;
      }
      if (sect === "unc" && line.startsWith("- ")) {
        const body = line.slice(2);
        if (/^none recorded\.?$/i.test(body)) continue;
        const unresolved = /^unresolved:\s*/i.test(body);
        const text = stripCites(body.replace(/^unresolved:\s*/i, ""));
        // an open item: a question for a caregiver, an observation to confirm, or one that disagrees (report.py _pending_text)
        const title = unresolved ? (/waiting for a caregiver to confirm/i.test(text) ? "Waiting for confirmation"
            : /disagrees with an earlier record/i.test(text) ? "Conflicting reports" : "Waiting for an answer")
          : /exact time/i.test(text) ? "Exact time unknown"
          : /conflicting/i.test(text) ? "Conflicting reports" : "Uncertain detail";
        out.uncertainties.push({ title, text, mids: citeIds(body) });
      }
    }
    return out;
  };

  // "Mon Sep 21, ~8 PM" -> "Sep 21 · Evening"; "Tue Sep 22" -> "Sep 22" (report.py when_text formats)
  const partOfDay = (h) => (h >= 5 && h < 12 ? "Morning" : h >= 12 && h < 17 ? "Afternoon" : h >= 17 && h < 22 ? "Evening" : "Night");
  const whenLabel = (when) => {
    const m = /^(?:[A-Z][a-z]{2} )?([A-Z][a-z]{2} \d{1,2})(.*)$/.exec(String(when ?? "").trim());
    if (!m) return String(when ?? "");
    const t = /(\d{1,2})(?::\d{2})?\s*(?:-\s*\d{1,2}(?::\d{2})?\s*)?(AM|PM)/.exec(m[2]);
    if (!t) return m[1];
    const h = (+t[1] % 12) + (t[2] === "PM" ? 12 : 0);
    return `${m[1]} · ${partOfDay(h)}`;
  };

  // RSS pubDate "Sat, 28 Sep 2026 14:00:00 GMT" -> "Sep 28"; empty or unparseable -> ""
  const shortDate = (s) => {
    const d = new Date(s ?? "");
    return !s || isNaN(d) ? "" : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  };

  // ---------- ask conversations ----------
  // "just now", "5 min ago", "3 h ago", "Yesterday", then "Sep 21" (with the year once it is not this year)
  const relTime = (iso, now = new Date()) => {
    const d = new Date(iso ?? "");
    if (!iso || isNaN(d)) return "";
    const min = Math.floor((now - d) / 60000);
    if (min < 1) return "just now";
    if (min < 60) return `${min} min ago`;
    const startOfDay = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const days = Math.round((startOfDay(now) - startOfDay(d)) / 86400000);
    if (days === 0) return `${Math.floor(min / 60)} h ago`;
    if (days === 1) return "Yesterday";
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric",
      ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}) });
  };

  // ---------- pet profile form ----------
  // Sex and reproductive status are two controls but one stored text (pets.sex), in the words the app has always
  // used: "female (spayed)", "male (intact)" ... A status that is not known is left out rather than written as intact.
  const SEX_STORED = {
    "female|yes": "female (spayed)", "female|no": "female (intact)", "female|unknown": "female",
    "male|yes": "male (neutered)", "male|no": "male (intact)", "male|unknown": "male",
    "unknown|yes": "spayed or neutered", "unknown|no": "intact", "unknown|unknown": null,
  };
  const formatSex = (sex, fixed) => SEX_STORED[`${sex || "unknown"}|${fixed || "unknown"}`] ?? null;
  // What a stored value means for the two controls. Older or hand-entered values ("FS", "Male, neutered",
  // "not spayed") are read as well as they can be; the form saves them unchanged unless the controls are changed.
  const parseSex = (value) => {
    const v = String(value || "").trim().toLowerCase();
    const sex = /^f[sic]?$|\b(female|queen)\b/.test(v) ? "female" : /^m[nci]?$|\b(male|tom)\b/.test(v) ? "male" : "unknown";
    const fixed = /\b(not|un)[ -]?(spayed|neutered|fixed|altered)|\b(intact|entire)\b|^[fm]i$/.test(v) ? "no"
      : /spay|neuter|castrat|\b(fixed|altered|desexed|sterili[sz]ed)\b|^(fs|mn|mc)$/.test(v) ? "yes" : "unknown";
    return { sex, fixed };
  };
  // the second control's label follows the first
  const fixedLabel = (sex) => (sex === "female" ? "Spayed" : sex === "male" ? "Neutered" : "Spayed or neutered");
  // "female (spayed)" -> "Female (spayed)": how Home shows it
  const sexLabel = (value) => { const t = String(value || "").trim(); return t ? t[0].toUpperCase() + t.slice(1) : ""; };

  // Common feline conditions for the Diagnosed conditions picker. `code` links an entry to a condition pack
  // (app/conditions/*.json): those drive the note types the agent extracts, group recommendations and newsletter
  // ranking, and are saved by code. The others, and anything typed, are saved by name, as before.
  const CONDITION_CATALOG = [
    { name: "Chronic kidney disease", code: "FCKD", aka: ["CKD", "kidney disease", "renal disease", "kidney failure", "CRF"] },
    { name: "Polycystic kidney disease", code: "FPKD", aka: ["PKD"] },
    { name: "Hyperthyroidism", code: "FHT", aka: ["thyroid", "overactive thyroid", "HT"] },
    { name: "Hypertension", code: "FHTN", aka: ["high blood pressure", "systemic hypertension", "HTN"] },
    { name: "Arthritis", code: "FOA", aka: ["osteoarthritis", "OA", "DJD", "joint disease"] },
    { name: "Dental disease", code: "FDEN", aka: ["periodontitis", "periodontal disease", "tooth resorption", "FORL", "gingivitis"] },
    { name: "Inflammatory bowel disease", code: "FIBD", aka: ["IBD", "chronic vomiting", "chronic enteropathy"] },
    { name: "Chronic constipation", code: "FCON", aka: ["constipation", "megacolon"] },
    { name: "Bladder stones", code: "FURO", aka: ["urolithiasis", "uroliths", "urinary stones", "bladder crystals"] },
    { name: "Anemia", code: "FANE", aka: ["anaemia"] },
    { name: "Diabetes mellitus", aka: ["diabetes", "DM", "sugar diabetes"] },
    { name: "Asthma", aka: ["feline asthma", "chronic bronchitis"] },
    { name: "Heart disease", aka: ["HCM", "cardiomyopathy", "hypertrophic cardiomyopathy", "heart murmur"] },
    { name: "Obesity", aka: ["overweight"] },
    { name: "Food allergies", aka: ["food allergy", "adverse food reaction", "food intolerance"] },
    { name: "Urinary tract disease", aka: ["FLUTD", "FIC", "cystitis", "idiopathic cystitis", "UTI", "urinary tract infection"] },
    { name: "Chronic pancreatitis", aka: ["pancreatitis"] },
    { name: "Cancer", aka: ["lymphoma", "neoplasia", "tumor", "tumour"] },
    { name: "Liver disease", aka: ["hepatic lipidosis", "fatty liver", "cholangitis"] },
    { name: "Feline immunodeficiency virus", aka: ["FIV"] },
    { name: "Feline leukemia virus", aka: ["FeLV"] },
    { name: "Skin allergies", aka: ["atopic dermatitis", "atopy", "flea allergy"] },
  ];
  const BREED_CATALOG = [
    { name: "Domestic shorthair", aka: ["DSH", "moggy", "moggie"] }, { name: "Domestic mediumhair", aka: ["DMH"] },
    { name: "Domestic longhair", aka: ["DLH"] }, { name: "Mixed breed", aka: ["mix", "mixed"] }, { name: "Unknown breed", aka: ["unknown", "not sure"] },
    ...["Abyssinian", "American Shorthair", "Bengal", "Birman", "Bombay", "British Shorthair", "Burmese", "Cornish Rex",
      "Devon Rex", "Exotic Shorthair", "Himalayan", "Maine Coon", "Manx", "Norwegian Forest Cat", "Oriental Shorthair",
      "Persian", "Ragdoll", "Russian Blue", "Savannah", "Scottish Fold", "Siamese", "Siberian", "Sphynx", "Tonkinese",
      "Turkish Angora", "Turkish Van"].map((name) => ({ name, aka: [] })),
  ];
  const fold = (t) => String(t || "").trim().replace(/\s+/g, " ").toLowerCase();
  // the catalog entry a typed text means: its name or one of its abbreviations, any case
  const matchOption = (catalog, text) => {
    const t = fold(text);
    return t ? catalog.find((o) => fold(o.name) === t || o.aka.some((a) => fold(a) === t)) || null : null;
  };
  // Suggestions for a search: exact name or abbreviation first, then names and abbreviations that start with it,
  // then words that start with it, then anything containing it. Entries already chosen are left out.
  const searchOptions = (catalog, query, exclude = [], limit = 8) => {
    const q = fold(query);
    const skip = new Set(exclude.map(fold));
    const score = (o) => {
      if (!q) return 3;
      const terms = [o.name, ...o.aka].map(fold);
      if (terms.includes(q)) return 0;
      if (terms.some((t) => t.startsWith(q))) return 1;
      if (terms.some((t) => t.split(/[\s(-]+/).some((w) => w.startsWith(q)))) return 2;
      if (terms.some((t) => t.includes(q))) return 3;
      return 9;
    };
    return catalog.map((o, i) => ({ o, i, s: score(o) })).filter((x) => x.s < 9 && !skip.has(fold(x.o.name)))
      .sort((a, b) => a.s - b.s || a.i - b.i).slice(0, limit).map((x) => x.o);
  };
  // A pet's stored conditions as the picker shows them: a pack condition under its catalog name (the stored
  // name can be the pack's longer one), anything else exactly as it was saved
  const conditionChoices = (stored) => {
    const out = [];
    for (const c of stored || []) {
      const code = typeof c === "string" ? null : c?.code || null;
      const name = typeof c === "string" ? c : c?.name || c?.code || "";
      const hit = (code && CONDITION_CATALOG.find((o) => o.code === code)) || matchOption(CONDITION_CATALOG, name);
      addChoice(out, hit ? { name: hit.name, code: hit.code || code } : { name, code });
    }
    return out;
  };
  // Adds a condition unless it is already there (same pack, or the same name in any case); true when added.
  // A typed name that is a catalog name or abbreviation becomes that entry ("ckd" -> Chronic kidney disease).
  const addChoice = (list, item) => {
    const name = String(item?.name || "").trim().replace(/\s+/g, " ");
    if (!name) return false;
    const hit = item.code ? null : matchOption(CONDITION_CATALOG, name);
    const entry = hit ? { name: hit.name, code: hit.code || null } : { name, code: item.code || null };
    if (list.some((c) => (entry.code && c.code === entry.code) || fold(c.name) === fold(entry.name))) return false;
    list.push(entry);
    return true;
  };
  // what the API is sent: a pack condition by its code (the API keeps the vet's notes on it), the rest by name
  const conditionPayload = (list) => list.map((c) => c.code || c.name);

  // ---------- record ----------
  // A note the agent processed without finding anything to record (no symptom, meal, medicine ...): no item,
  // no question, no answer. Without a word from the app it looks saved, so the caller says it is not.
  const nothingRecorded = (r) => !!r && r.status === "done" && !(r.items || []).length;

  // ---------- group discussion ----------
  // A centred time separator goes before the first message, on a new calendar day and after more than five minutes
  // of quiet; consecutive messages from one sender between separators form a group that shows the sender once.
  // Times are formatted for the reader's time zone (tz: an IANA name, for the tests; undefined = this device's).
  const CHAT_GAP_MS = 5 * 60 * 1000;
  const nbsp = (s) => s.replace(/[\u202f\u00a0]/g, " ");       // newer ICU puts a narrow space before AM/PM
  const zonedDay = (d, tz) => {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(d).map((x) => [x.type, x.value]));
    return `${p.year}-${p.month}-${p.day}`;
  };
  const prevDay = (key) => {
    const [y, m, d] = key.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d - 1)).toISOString().slice(0, 10);
  };
  // "10:35 AM" today, "Yesterday, 10:35 AM", "December 12, 10:35 AM" this year, "December 12, 2025, 10:35 AM" before
  function chatStamp(iso, now = new Date(), tz) {
    const d = new Date(iso);
    if (isNaN(d)) return "";
    const time = nbsp(d.toLocaleTimeString("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" }));
    const day = zonedDay(d, tz), today = zonedDay(now, tz);
    if (day === today) return time;
    if (day === prevDay(today)) return `Yesterday, ${time}`;
    const md = d.toLocaleDateString("en-US", { timeZone: tz, month: "long", day: "numeric" });
    return day.slice(0, 4) === today.slice(0, 4) ? `${md}, ${time}` : `${md}, ${day.slice(0, 4)}, ${time}`;
  }
  // the full time of one message, for screen readers and the hover title
  const chatFullTime = (iso, tz) => {
    const d = new Date(iso);
    return isNaN(d) ? "" : nbsp(d.toLocaleString("en-US", { timeZone: tz, dateStyle: "full", timeStyle: "short" }));
  };
  // messages (oldest first) -> [{kind:"stamp", label, iso} | {kind:"msg", m, mine, first, last}]
  // mine compares the signed-in user's id with the message's author_id, never the display name
  function chatLayout(messages, meId, now = new Date(), tz) {
    const out = [];
    let prevT = null, prevSender = null, prevMsg = null;
    for (const m of messages || []) {
      const t = new Date(m.created_at);
      const stamp = !prevMsg || isNaN(t) || isNaN(prevT) || zonedDay(t, tz) !== zonedDay(prevT, tz) || t - prevT > CHAT_GAP_MS;
      if (stamp) {
        const label = chatStamp(m.created_at, now, tz);
        if (label) out.push({ kind: "stamp", label, iso: m.created_at });
      }
      const sender = m.author_id != null ? `id:${m.author_id}` : `name:${m.author ?? ""}`;
      const first = stamp || sender !== prevSender;
      if (!first) prevMsg.last = false;
      prevMsg = { kind: "msg", m, mine: meId != null && m.author_id === meId, first, last: true };
      out.push(prevMsg);
      prevT = t; prevSender = sender;
    }
    return out;
  }

  return { chatStamp, chatFullTime, chatLayout, CHAT_GAP_MS,
           reportRangeError, reportPeriodLabel, daysInMonth, monthJump, yearPageStart,
           formatSex, parseSex, fixedLabel, sexLabel, CONDITION_CATALOG, BREED_CATALOG, matchOption, searchOptions,
           conditionChoices, addChoice, conditionPayload,
           esc, fmt, apiErrorMessage, networkErrorMessage, errBox, RANK, canRole, attrs, answerHtml, sourcesHtml, clampRange,
           initials, ageYears, ageText, humanize, whyLabel, citeIds, stripCites, citeOrder, numberCites, parseReport, whenLabel, shortDate, relTime,
           PET_HUES, petHue, petInitial, speciesIcon, photosFor, isPhotoNote,
           factLabel, eventFacts, uncertainNote, eventTime, evidenceLabel, newsTopic, newsTags, conditionTag, nothingRecorded,
           featuredDemo };
})();

if (typeof module !== "undefined") module.exports = BP;
