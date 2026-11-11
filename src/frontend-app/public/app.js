// BetterPaws - vanilla JS client (single user, no images)
const $ = (s) => document.querySelector(s);

// ---------- network ----------
// Every request has a timeout and every caller handles failure: a dead request must never
// leave the UI blank or stuck on "Loading...".
const api = async (path, { timeout = 25000, ...opts } = {}) => {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const r = await fetch(path, {
      headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
      ...opts,
      signal: ctrl.signal,
    });
    if (!r.ok) throw new Error(`${r.status} ${r.statusText} - ${(await r.text()).slice(0, 200)}`);
    return await r.json();
  } catch (e) {
    if (e.name === "AbortError") throw new Error(`No answer after ${Math.round(timeout / 1000)}s. The service may still be starting up.`);
    if (e.name === "TypeError") throw new Error("Cannot reach the server. Check that the api container is running.");
    throw e;
  } finally {
    clearTimeout(timer);
  }
};
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (iso) => { const d = new Date(iso); return isNaN(d) ? "unknown time" : d.toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }); };

// ---------- failure surfaces ----------
const errBox = (e, retryId) => `<div class="err"><b>Something went wrong.</b>
  <div class="small">${esc(e.message)}</div>
  ${retryId ? `<div class="row"><button class="ghost" id="${retryId}">Try again</button></div>` : ""}</div>`;

function toast(msg) {
  let el = $("#toast");
  if (!el) { el = document.createElement("div"); el.id = "toast"; document.body.appendChild(el); }
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => el.classList.remove("show"), 6000);
}

// one click = one request: the button stays disabled until the request settles
async function busy(btn, label, fn) {
  if (btn.disabled) return;
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spin"></span>${esc(label)}`;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = old; }
}

// ---------- tabs ----------
// The open tab survives a refresh. localStorage can be unavailable (private window, blocked site data),
// so every access is guarded and the app falls back to Home.
const TAB_KEY = "betterpaws.tab";
const remember = (k, v) => { try { localStorage.setItem(k, v); } catch { /* not worth telling the user */ } };
const recall = (k) => { try { return localStorage.getItem(k); } catch { return null; } };

function openTab(name, { load = true } = {}) {
  const btn = document.querySelector(`nav button[data-tab="${name}"]`);
  if (!btn) return openTab("home", { load });
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("on", x === btn));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === name));
  remember(TAB_KEY, name);
  if (load) ({ home: loadHome, record: loadPending, groups: loadGroups })[name]?.();
}
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => openTab(b.dataset.tab));

// ---------- 01 home ----------
function attrs(a) {
  return Object.entries(a).filter(([, v]) => typeof v !== "object").map(([k, v]) => `<span class="tag">${esc(k)}: ${esc(v)}</span>`).join("");
}
// retries while the stack is still coming up, so an early page load does not leave a blank app
async function loadHome(attempt = 0) {
  try {
    const me = await api("/api/me");
    const p = me.pet;
    $("#petname").textContent = p.name;
    $("#profile").innerHTML = `<b>${esc(p.name)}</b> - ${esc(p.breed)}, ${esc(p.sex)}<br>
      <span class="muted">Condition:</span> ${p.conditions.map((c) => esc(c.name)).join(", ")}<br>
      <span class="muted">Care plan:</span> ${p.care_plan.map(esc).join("; ")}<br>
      <span class="muted">Signed in as</span> ${esc(me.user.display_name)} (owner)`;
    setVoiceAvailable(me.capabilities?.voice !== false);
    const tl = await api("/api/timeline?limit=30");
    $("#timeline").innerHTML = tl.map((e) => `<div class="ev ${e.uncertain_fields.length ? "unc" : ""}">
      <b>${esc(e.event_type)}</b> <span class="muted small">${e.time_certainty === "day" ? new Date(e.occurred_start).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) : fmt(e.occurred_start)} (${esc(e.time_certainty)}) v${e.current_version}</span><br>
      ${attrs(e.attributes)} ${e.uncertain_fields.length ? '<span class="tag">uncertain: ' + esc(e.uncertain_fields.join(",")) + "</span>" : ""}
      <div class="small muted">evidence: ${e.evidence.map((x) => `<a class="cite" data-mid="${x.message_id}" data-rel="${x.relation}">${x.message_id}</a> (${x.relation})`).join(", ")}</div></div>`).join("") || "<p class='muted'>No events yet.</p>";
    bindCites();
  } catch (e) {
    if (attempt < 5) {   // the api container may still be starting
      $("#profile").innerHTML = `<span class="spin"></span>Starting up... (${attempt + 1}/5)`;
      setTimeout(() => loadHome(attempt + 1), 2000);
      return;
    }
    $("#profile").innerHTML = errBox(e, "retryhome");
    $("#timeline").innerHTML = "";
    $("#retryhome").onclick = () => loadHome();
  }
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
    evAudio.play().catch(() => toast("Could not play this voice note."));
  };
  evidence.showModal();
}

// ---------- 02 record ----------
let rec, chunks = [], replyTo = null, voiceOn = true;
const mic = $("#mic");

// STT_BACKEND=none is the default in .env.example, so a fresh deployment has no speech backend.
// Showing a dead microphone makes that look broken; say it instead.
function setVoiceAvailable(on) {
  voiceOn = on;
  mic.disabled = !on;
  mic.title = on ? "Hold to record" : "Voice notes are off in this deployment";
  $("#micstate").textContent = on ? "Hold to record" : "Voice notes are off here - type your note below";
}
async function startRec() {
  if (!voiceOn) { toast("Voice notes are off in this deployment. Type the note instead."); return; }
  if (rec?.state === "recording") return;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("unsupported");
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    rec = new MediaRecorder(stream); chunks = [];
    rec.ondataavailable = (e) => chunks.push(e.data);
    rec.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(chunks, { type: rec.mimeType });
      const fd = new FormData(); fd.append("file", blob, "note." + (rec.mimeType.includes("ogg") ? "ogg" : "webm"));
      if (replyTo) fd.append("reply_to", replyTo);
      $("#micstate").innerHTML = `<span class="spin"></span>Transcribing...`;
      try { showAgent(await api("/api/observations/audio", { method: "POST", body: fd, timeout: 60000 })); }
      catch (e) { $("#micstate").textContent = "Hold to record"; $("#agentout").innerHTML = errBox(e); }
    };
    rec.start(); mic.classList.add("rec"); $("#micstate").textContent = "Recording... release to send";
  } catch {
    mic.classList.remove("rec");
    $("#micstate").textContent = "Hold to record";
    toast(window.isSecureContext === false
      ? "Recording needs https or localhost. Type the note instead."
      : "No microphone access. Allow it in your browser, or type the note instead.");
  }
}
function stopRec() { if (rec?.state === "recording") { rec.stop(); mic.classList.remove("rec"); } }
mic.onmousedown = mic.ontouchstart = (e) => { e.preventDefault(); startRec(); };
// release anywhere stops the recording: releasing off the button used to leave the mic open
document.addEventListener("mouseup", stopRec);
document.addEventListener("touchend", stopRec);
$("#sendtext").onclick = () => busy($("#sendtext"), "Sending", async () => {
  const text = $("#typed").value.trim(); if (!text) return;
  $("#typed").value = "";
  try { showAgent(await api("/api/observations/text", { method: "POST", body: JSON.stringify({ text, reply_to: replyTo }), timeout: 60000 })); }
  catch (e) { $("#typed").value = text; $("#agentout").innerHTML = errBox(e); }
});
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
  try {
    const ps = await api("/api/pending");
    $("#pending").innerHTML = ps.map((p) => `<div class="card pend"><span class="tag">${esc(p.kind)}</span>${p.decision && p.decision !== p.kind ? ` <span class="tag">${esc(p.decision)}</span>` : ""}
      <div class="small muted">"${esc(p.transcript)}"</div>
      <div>${esc(p.question || (p.candidate.event_type + " - " + JSON.stringify(p.candidate.attributes)))}</div>
      <div class="row">${(p.options || []).map((o) => `<button class="ghost" data-pid="${p.pending_id}" data-choice="${o}">${o.replace("_", " ")}</button>`).join("")}</div></div>`).join("") || "<p class='muted'>Nothing pending.</p>";
    document.querySelectorAll("[data-pid]").forEach((b) => b.onclick = () => busy(b, "Saving", async () => {
      try { await api(`/api/pending/${b.dataset.pid}`, { method: "POST", body: JSON.stringify({ choice: b.dataset.choice }) }); loadPending(); }
      catch (e) { toast(e.message); }
    }));
  } catch (e) {
    $("#pending").innerHTML = errBox(e, "retrypend");
    $("#retrypend").onclick = loadPending;
  }
}

// ---------- 03 report ----------
// A report can only cover days that have happened, and the range has to run forwards.
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
function clampDates(changed) {
  const from = $("#rfrom"), to = $("#rto"), max = today();
  from.max = to.max = max;
  if (from.value > max) from.value = max;
  if (to.value > max) to.value = max;
  // whichever field the user just touched is the one they meant; move the other one
  if (from.value && to.value && from.value > to.value) {
    if (changed === "to") from.value = to.value; else to.value = from.value;
  }
  from.max = to.value || max;          // the native picker greys out impossible days
  to.min = from.value || "";
}
$("#rfrom").onchange = () => clampDates("from");
$("#rto").onchange = () => clampDates("to");
clampDates();

$("#mkreport").onclick = () => busy($("#mkreport"), "Building", async () => {
  clampDates();
  if (!$("#rfrom").value || !$("#rto").value) { toast("Pick both a start and an end date."); return; }
  $("#reportout").innerHTML = `<span class="spin"></span>Building the report...`;
  try {
    const r = await api("/api/reports", { method: "POST", body: JSON.stringify({ start: $("#rfrom").value, end: $("#rto").value }), timeout: 60000 });
    const html = esc(r.markdown)
      .replace(/^### (.*)$/gm, "<h3>$1</h3>").replace(/^## (.*)$/gm, "<h2>$1</h2>").replace(/^# (.*)$/gm, "<h1>$1</h1>")
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(?<!\w)_(.+?)_(?!\w)/g, "<i>$1</i>").replace(/^- (.*)$/gm, "&bull; $1")
      .replace(/\[(m[\w-]+)\]/g, '<a class="cite" data-mid="$1">[$1]</a>').replace(/\n/g, "<br>");
    $("#reportout").innerHTML = html + `<div class="row"><a href="/api/reports/${r.report_id}.pdf"><button>Export PDF</button></a></div>`;
    bindCites();
  } catch (e) {
    $("#reportout").innerHTML = errBox(e, "retryrep");
    $("#retryrep").onclick = () => $("#mkreport").click();
  }
});

// ---------- 04 ask ----------
$("#askbtn").onclick = () => busy($("#askbtn"), "Asking", async () => {
  const q = $("#question").value.trim(); if (!q) return;
  $("#question").value = "";
  $("#chat").insertAdjacentHTML("beforeend", `<div class="bubble me">${esc(q)}</div>`);
  // placeholder so the first question (reranker warm-up, ~3s) does not look frozen
  $("#chat").insertAdjacentHTML("beforeend", `<div class="bubble bot" id="thinking"><span class="spin"></span>Searching the care library...</div>`);
  $("#chat").lastElementChild.scrollIntoView({ block: "nearest" });
  try {
    const a = await api("/api/ask", { method: "POST", body: JSON.stringify({ question: q }), timeout: 45000 });
    const src = (a.citations || []).map((c) => `<div class="small">[${c.n}] <a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.title)}</a> - ${esc(c.publisher)}</div>`).join("");
    // the model is asked for plain text; if it still sends bullets or bold, render them (after escaping)
    const body = esc(a.answer).replace(/^\s*[*-] (.*)$/gm, "&bull; $1").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>");
    $("#thinking").outerHTML = `<div class="bubble bot">${body}${src ? "<hr>" + src : ""}</div>`;
  } catch (e) {
    $("#thinking").outerHTML = `<div class="bubble bot">${errBox(e)}</div>`;
  }
  $("#chat").lastElementChild.scrollIntoView({ block: "nearest" });
});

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
  try {
    const [rec, all] = await Promise.all([api("/api/groups/recommended"), api(`/api/groups?search=${encodeURIComponent($("#gsearch").value)}`)]);
    $("#grec").innerHTML = rec.map((g) => gcard(g, true)).join("") || "<p class='muted'>No new recommendations.</p>";
    $("#glist").innerHTML = all.map((g) => gcard(g, false)).join("") || "<p class='muted'>No groups match that search.</p>";
    document.querySelectorAll("[data-join]").forEach((b) => b.onclick = () => busy(b, "Joining", async () => {
      try { await api(`/api/groups/${b.dataset.join}/join`, { method: "POST" }); loadGroups(); } catch (e) { toast(e.message); }
    }));
    document.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => openChat(b.dataset.open));
  } catch (e) {
    $("#grec").innerHTML = errBox(e, "retrygrp");
    $("#glist").innerHTML = "";
    $("#retrygrp").onclick = loadGroups;
  }
}
$("#gsearch").oninput = () => loadGroups();
async function openChat(gid) {
  try {
    const ms = (await api(`/api/groups/${gid}/messages`)).reverse();
    $("#gchat").classList.remove("hidden");
    $("#gchat").innerHTML = ms.map((m) => `<div class="small"><b>${esc(m.author)}</b> ${esc(m.body)} <a class="cite" data-rep="${m.id}">report</a></div>`).join("") +
      `<div class="row"><input id="gmsg" placeholder="Write a message"><button id="gsend">Send</button></div>`;
    $("#gsend").onclick = () => busy($("#gsend"), "Sending", async () => {
      const body = $("#gmsg").value.trim(); if (!body) return;
      try { await api(`/api/groups/${gid}/messages`, { method: "POST", body: JSON.stringify({ body }) }); openChat(gid); } catch (e) { toast(e.message); }
    });
    document.querySelectorAll("[data-rep]").forEach((a) => a.onclick = async () => {
      try { await api(`/api/groups/messages/${a.dataset.rep}/report`, { method: "POST" }); openChat(gid); } catch (e) { toast(e.message); }
    });
  } catch (e) {
    $("#gchat").classList.remove("hidden");
    $("#gchat").innerHTML = errBox(e);
  }
}
$("#loadnews").onclick = () => busy($("#loadnews"), "Loading", async () => {
  $("#newslist").innerHTML = `<span class="spin"></span>Fetching local news...`;
  try {
    const r = await api(`/api/newsletter?zip=${encodeURIComponent($("#zip").value)}&radius=${encodeURIComponent($("#radius").value)}`, { timeout: 40000 });
    const area = (r.items[0] && r.items[0].area) || `ZIP ${r.zip}`;
    $("#newslist").innerHTML = `<p class='muted small'>Within ${esc(r.radius)} mi: ${esc(area)} (${esc(r.scope || "")})</p>` +
      (r.fallback ? "<p class='muted small'>Live sources unavailable - showing saved items.</p>" : "") +
      (r.items.map((i) => `<div class="card"><a href="${esc(i.link)}" target="_blank" rel="noopener">${esc(i.title)}</a><div class="small muted">${esc(i.source || "")} - ${esc(i.published || "")} - ${esc(i.area || "")}</div></div>`).join("")
        || "<p class='muted'>No items for this area.</p>");
  } catch (e) {
    $("#newslist").innerHTML = errBox(e, "retrynews");
    $("#retrynews").onclick = () => $("#loadnews").click();
  }
});

openTab(recall(TAB_KEY) || "home");
