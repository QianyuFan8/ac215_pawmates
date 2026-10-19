// BetterPaws Lite - vanilla JS client (single user, no images)
const $ = (s) => document.querySelector(s);
const api = async (path, opts = {}) => {
  const r = await fetch(path, { headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}, ...opts });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
};
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (iso) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

// ---------- tabs ----------
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("on", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === b.dataset.tab));
  ({ home: loadHome, record: loadPending, groups: loadGroups })[b.dataset.tab]?.();
});

// ---------- 01 home ----------
function attrs(a) {
  return Object.entries(a).filter(([, v]) => typeof v !== "object").map(([k, v]) => `<span class="tag">${esc(k)}: ${esc(v)}</span>`).join("");
}
async function loadHome() {
  const me = await api("/api/me");
  const p = me.pet;
  $("#petname").textContent = p.name;
  $("#profile").innerHTML = `<b>${esc(p.name)}</b> - ${esc(p.breed)}, ${esc(p.sex)}<br>
    <span class="muted">Condition:</span> ${p.conditions.map((c) => esc(c.name)).join(", ")}<br>
    <span class="muted">Care plan:</span> ${p.care_plan.map(esc).join("; ")}<br>
    <span class="muted">Signed in as</span> ${esc(me.user.display_name)} (owner)`;
  const tl = await api("/api/timeline?limit=30");
  $("#timeline").innerHTML = tl.map((e) => `<div class="ev ${e.uncertain_fields.length ? "unc" : ""}">
    <b>${esc(e.event_type)}</b> <span class="muted small">${e.time_certainty === "day" ? new Date(e.occurred_start).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) : fmt(e.occurred_start)} (${esc(e.time_certainty)}) v${e.current_version}</span><br>
    ${attrs(e.attributes)} ${e.uncertain_fields.length ? '<span class="tag">uncertain: ' + esc(e.uncertain_fields.join(",")) + "</span>" : ""}
    <div class="small muted">evidence: ${e.evidence.map((x) => `<a class="cite" data-mid="${x.message_id}" data-rel="${x.relation}">${x.message_id}</a> (${x.relation})`).join(", ")}</div></div>`).join("") || "<p class='muted'>No events yet.</p>";
  bindCites();
}
function bindCites() {
  document.querySelectorAll("[data-mid]").forEach((a) => a.onclick = () => showEvidence(a.dataset.mid, a.dataset.rel));
}
// evidence dialog: the transcript behind a citation; audio only when the note was recorded
const evidence = $("#evidence");
let evAudio = null;
evidence.onclose = () => { evAudio?.pause(); evAudio = null; };
async function showEvidence(mid, relation) {
  let m;
  try { m = await api(`/api/messages/${encodeURIComponent(mid)}`); } catch { m = null; }
  evidence.innerHTML = !m ? `<p>Message ${esc(mid)} not found.</p><div class="row"><button id="evclose">Close</button></div>` : `
    <b>${esc(m.message_id)}</b> <span class="muted small">${fmt(m.submitted_at)} · ${m.modality === "audio" ? "voice note" : "typed note"}${relation ? " · " + esc(relation) : ""}</span>
    ${m.reply_to ? `<div class="small muted">answering ${esc(m.reply_to)}: "${esc(m.reply_to_transcript)}"</div>` : ""}
    <blockquote>${esc(m.transcript)}</blockquote>
    <div class="row">${m.has_audio ? '<button id="evplay" class="ghost">Play voice note</button>' : ""}<button id="evclose">Close</button></div>`;
  $("#evclose").onclick = () => evidence.close();
  if (m?.has_audio) $("#evplay").onclick = () => {
    evAudio?.pause();
    evAudio = new Audio(`/api/messages/${encodeURIComponent(mid)}/audio`);
    evAudio.play().catch(() => alert("Could not play this voice note"));
  };
  evidence.showModal();
}

// ---------- 02 record ----------
let rec, chunks = [], replyTo = null;
const mic = $("#mic");
async function startRec() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  rec = new MediaRecorder(stream); chunks = [];
  rec.ondataavailable = (e) => chunks.push(e.data);
  rec.onstop = async () => {
    stream.getTracks().forEach((t) => t.stop());
    const blob = new Blob(chunks, { type: rec.mimeType });
    const fd = new FormData(); fd.append("file", blob, "note." + (rec.mimeType.includes("ogg") ? "ogg" : "webm"));
    if (replyTo) fd.append("reply_to", replyTo);
    $("#micstate").textContent = "Transcribing...";
    showAgent(await api("/api/observations/audio", { method: "POST", body: fd }));
  };
  rec.start(); mic.classList.add("rec"); $("#micstate").textContent = "Recording... release to send";
}
function stopRec() { if (rec?.state === "recording") { rec.stop(); mic.classList.remove("rec"); } }
mic.onmousedown = mic.ontouchstart = (e) => { e.preventDefault(); startRec(); };
mic.onmouseup = mic.ontouchend = mic.onmouseleave = stopRec;
$("#sendtext").onclick = async () => {
  const text = $("#typed").value.trim(); if (!text) return;
  $("#typed").value = "";
  showAgent(await api("/api/observations/text", { method: "POST", body: JSON.stringify({ text, reply_to: replyTo }) }));
};
function showAgent(r) {
  replyTo = null; $("#micstate").textContent = "Hold to record";
  let h = `<div class="card"><div class="muted small">You said</div>"${esc(r.transcript)}"<hr>`;
  if (r.status === "query") h += `<pre>${esc(r.answer.text)}</pre>`;
  for (const it of r.items || []) {
    h += `<div><span class="tag">${esc(it.decision)}</span>`;
    if (it.decision === "clarify") { h += esc(it.question) + " <i class='muted'>(answer by recording or typing now)</i>"; replyTo = r.message_id; }
    else if (it.question) h += esc(it.question);
    else if (it.candidate) h += `${esc(it.candidate.event_type)} ${attrs(it.candidate.attributes)}`;
    else if (it.event_id) h += `saved to ${esc(it.event_id)}`;
    h += "</div>";
  }
  $("#agentout").innerHTML = h + "</div>";
  loadPending();
}
async function loadPending() {
  const ps = await api("/api/pending");
  $("#pending").innerHTML = ps.map((p) => `<div class="card pend"><span class="tag">${esc(p.kind)}</span> <span class="tag">${esc(p.decision)}</span>
    <div class="small muted">"${esc(p.transcript)}"</div>
    <div>${esc(p.question || (p.candidate.event_type + " - " + JSON.stringify(p.candidate.attributes)))}</div>
    <div class="row">${(p.options || []).map((o) => `<button class="ghost" data-pid="${p.pending_id}" data-choice="${o}">${o.replace("_", " ")}</button>`).join("")}</div></div>`).join("") || "<p class='muted'>Nothing pending.</p>";
  document.querySelectorAll("[data-pid]").forEach((b) => b.onclick = async () => {
    await api(`/api/pending/${b.dataset.pid}`, { method: "POST", body: JSON.stringify({ choice: b.dataset.choice }) });
    loadPending();
  });
}

// ---------- 03 report ----------
$("#mkreport").onclick = async () => {
  $("#reportout").innerHTML = "Building...";
  const r = await api("/api/reports", { method: "POST", body: JSON.stringify({ start: $("#rfrom").value, end: $("#rto").value }) });
  const html = esc(r.markdown)
    .replace(/^### (.*)$/gm, "<h3>$1</h3>").replace(/^## (.*)$/gm, "<h2>$1</h2>").replace(/^# (.*)$/gm, "<h1>$1</h1>")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(?<!\w)_(.+?)_(?!\w)/g, "<i>$1</i>").replace(/^- (.*)$/gm, "&bull; $1")
    .replace(/\[(m[\w-]+)\]/g, '<a class="cite" data-mid="$1">[$1]</a>').replace(/\n/g, "<br>");
  $("#reportout").innerHTML = html + `<div class="row"><a href="/api/reports/${r.report_id}.pdf"><button>Export PDF</button></a></div>`;
  bindCites();
};

// ---------- 04 ask ----------
$("#askbtn").onclick = async () => {
  const q = $("#question").value.trim(); if (!q) return;
  $("#question").value = "";
  $("#chat").insertAdjacentHTML("beforeend", `<div class="bubble me">${esc(q)}</div>`);
  const a = await api("/api/ask", { method: "POST", body: JSON.stringify({ question: q }) });
  const src = (a.citations || []).map((c) => `<div class="small">[${c.n}] <a href="${esc(c.url)}" target="_blank">${esc(c.title)}</a> - ${esc(c.publisher)}</div>`).join("");
  // the model is asked for plain text; if it still sends bullets or bold, render them (after escaping)
  const body = esc(a.answer).replace(/^\s*[*-] (.*)$/gm, "&bull; $1").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>");
  $("#chat").insertAdjacentHTML("beforeend", `<div class="bubble bot">${body}${src ? "<hr>" + src : ""}</div>`);
};

// ---------- 05 groups + newsletter ----------
document.querySelectorAll(".seg button").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
  $("#grp").classList.toggle("hidden", b.dataset.sub !== "grp");
  $("#news").classList.toggle("hidden", b.dataset.sub !== "news");
});
const gcard = (g, rec) => `<div class="card"><b>${esc(g.name)}</b> ${rec ? `<span class="tag">match ${g.score}: ${g.why.join(", ")}</span>` : ""}
  <div class="small muted">${esc(g.description)}</div>
  <div class="row">${g.joined ? `<button class="ghost" data-open="${g.group_id}">Open chat</button>` : `<button data-join="${g.group_id}">Join</button>`}</div></div>`;
async function loadGroups() {
  const [rec, all] = await Promise.all([api("/api/groups/recommended"), api(`/api/groups?search=${encodeURIComponent($("#gsearch").value)}`)]);
  $("#grec").innerHTML = rec.map((g) => gcard(g, true)).join("") || "<p class='muted'>No new recommendations.</p>";
  $("#glist").innerHTML = all.map((g) => gcard(g, false)).join("");
  document.querySelectorAll("[data-join]").forEach((b) => b.onclick = async () => { await api(`/api/groups/${b.dataset.join}/join`, { method: "POST" }); loadGroups(); });
  document.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => openChat(b.dataset.open));
}
$("#gsearch").oninput = () => loadGroups();
async function openChat(gid) {
  const ms = (await api(`/api/groups/${gid}/messages`)).reverse();
  $("#gchat").classList.remove("hidden");
  $("#gchat").innerHTML = ms.map((m) => `<div class="small"><b>${esc(m.author)}</b> ${esc(m.body)} <a class="cite" data-rep="${m.id}">report</a></div>`).join("") +
    `<div class="row"><input id="gmsg" placeholder="Write a message"><button id="gsend">Send</button></div>`;
  $("#gsend").onclick = async () => { await api(`/api/groups/${gid}/messages`, { method: "POST", body: JSON.stringify({ body: $("#gmsg").value }) }); openChat(gid); };
  document.querySelectorAll("[data-rep]").forEach((a) => a.onclick = async () => { await api(`/api/groups/messages/${a.dataset.rep}/report`, { method: "POST" }); openChat(gid); });
}
$("#loadnews").onclick = async () => {
  $("#newslist").innerHTML = "Loading...";
  const r = await api(`/api/newsletter?zip=${$("#zip").value}&radius=${$("#radius").value}`);
  $("#newslist").innerHTML = (r.fallback ? "<p class='muted small'>Live sources unavailable - showing saved items.</p>" : "") +
    r.items.map((i) => `<div class="card"><a href="${esc(i.link)}" target="_blank">${esc(i.title)}</a><div class="small muted">${esc(i.source || "")} - ${esc(i.published || "")} - ${esc(i.area || "")}</div></div>`).join("");
};

loadHome();
