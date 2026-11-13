// BetterPaws - vanilla JS client: one caregiver at a time, many pets, role-based access (no images)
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
    if (r.status === 401) {
      if (/bp_user=/.test(document.cookie)) {   // the demo identity no longer exists (or sign-in is now required): start over
        document.cookie = "bp_user=; path=/; max-age=0";
        location.reload();
      } else showLogin();                       // AUTH_MODE=google and no (or an expired) session
    }
    if (!r.ok) {
      const t = await r.text();
      let detail = t; try { detail = JSON.parse(t).detail ?? t; } catch { /* not JSON */ }
      const err = new Error(`${r.status} - ${String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 200)}`);
      err.status = r.status;
      throw err;
    }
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
  applyRole();
}
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => openTab(b.dataset.tab));

// ---------- who is signed in, which pet ----------
// ME = /api/me (user + every pet they care for, with their role); PET = the pet the app is showing.
// Every pet route is /api/pets/{pet_id}/...; the server checks the role again, the UI only hides what would fail.
const PET_KEY = "betterpaws.pet";
const RANK = { viewer: 1, editor: 2, owner: 3 };
let ME = null, PET = null;
const P = (path = "") => `/api/pets/${encodeURIComponent(PET.pet_id)}${path}`;
const can = (role) => !!PET && RANK[PET.role] >= RANK[role];
const roleTag = (role) => `<span class="tag ${role === "owner" ? "owner" : ""}">${esc(role)}</span>`;
const day = (iso) => new Date(iso).toLocaleDateString([], { month: "short", day: "numeric" });

async function loadMe() {
  ME = await api("/api/me");
  PET = ME.pets.find((p) => p.pet_id === recall(PET_KEY)) || ME.pets[0] || null;
  const ps = $("#petsel");
  ps.innerHTML = ME.pets.map((p) => `<option value="${esc(p.pet_id)}" ${p === PET ? "selected" : ""}>${esc(p.name)}${p.role === "owner" ? "" : ` (${esc(p.role)})`}</option>`).join("");
  ps.classList.toggle("hidden", !ME.pets.length);
  setVoiceAvailable(ME.capabilities?.voice !== false);
  if (!$("#zip").dataset.touched) $("#zip").value = ME.user.zip_code || $("#zip").value;
  $("#signout").classList.toggle("hidden", ME.auth_mode !== "google");
  // the switcher: anyone in demo mode; under real sign-in only while signed in as a demo caregiver
  if ((ME.auth_mode === "demo" || (ME.demo_login && ME.user.is_demo)) && !$("#usersel").options.length) {
    try {
      const us = await api("/api/demo/users");
      $("#usersel").innerHTML = us.map((u) => `<option value="${esc(u.user_id)}" ${u.user_id === ME.user.user_id ? "selected" : ""}>${esc(u.display_name)}</option>`).join("");
      $("#usersel").classList.remove("hidden");
    } catch { /* no switcher, the default user stays */ }
  }
  applyRole();
}
$("#petsel").onchange = () => {
  PET = ME.pets.find((p) => p.pet_id === $("#petsel").value) || PET;
  remember(PET_KEY, PET.pet_id);
  replyTo = null;
  $("#agentout").innerHTML = ""; $("#reportout").innerHTML = "";
  openTab(document.querySelector("nav button.on")?.dataset.tab ?? "home");
};
// demo only: become another caregiver. AUTH_MODE=demo: a cookie the server trusts, so <audio> and PDF links
// carry it too. Real sign-in: a new session for that demo caregiver. Either way reload resets all state.
$("#usersel").onchange = async () => {
  if (ME.auth_mode === "google") {
    try { await api("/api/auth/demo", { method: "POST", body: JSON.stringify({ user_id: $("#usersel").value }) }); }
    catch (e) { toast(e.message); return; }
  } else {
    document.cookie = `bp_user=${encodeURIComponent($("#usersel").value)}; path=/; max-age=31536000; samesite=lax`;
  }
  location.reload();
};
$("#signout").onclick = () => busy($("#signout"), "Signing out", async () => {
  try { await api("/api/auth/logout", { method: "POST" }); } catch (e) { toast(e.message); return; }
  location.reload();
});

// ---------- sign in (AUTH_MODE=google) ----------
// No session: hide the app, show Google's button and the demo caregivers. Google gives the page an ID token,
// the server checks it and answers with an HttpOnly session cookie (this script never holds a lasting
// credential), then the page reloads signed in.
let loginShown = false;
async function showLogin() {
  if (loginShown) return;
  loginShown = true;
  document.body.classList.add("signedout");
  $("#login").classList.remove("hidden");
  let cfg;
  try { cfg = await api("/api/auth/config"); } catch (e) { $("#loginerr").innerHTML = errBox(e); return; }
  if (cfg.google_client_id) {
    const s = document.createElement("script");
    s.src = "https://accounts.google.com/gsi/client";
    s.async = true;
    s.onload = () => {
      google.accounts.id.initialize({ client_id: cfg.google_client_id, callback: signedInWithGoogle, ux_mode: "popup" });
      google.accounts.id.renderButton($("#gbtn"), { theme: "outline", size: "large", text: "signin_with", shape: "pill" });
    };
    s.onerror = () => { $("#loginerr").textContent = "Could not load Google sign-in (offline, or blocked by an extension)."; };
    document.head.appendChild(s);
  }
  if (cfg.demo_login) {
    try {
      const us = await api("/api/demo/users");
      $("#demousers").innerHTML = us.map((u) => `<button class="ghost" data-demo="${esc(u.user_id)}">${esc(u.display_name)}
        <span class="small">(${u.pets} pet${u.pets === 1 ? "" : "s"})</span></button>`).join("");
      document.querySelectorAll("[data-demo]").forEach((b) => b.onclick = () => busy(b, "Signing in", async () => {
        try { await api("/api/auth/demo", { method: "POST", body: JSON.stringify({ user_id: b.dataset.demo }) }); location.reload(); }
        catch (e) { toast(e.message); }
      }));
      $("#demobox").classList.remove("hidden");
    } catch { /* demo sign-in unavailable: Google only */ }
  }
}
async function signedInWithGoogle(resp) {
  try {
    await api("/api/auth/google", { method: "POST", body: JSON.stringify({ credential: resp.credential }) });
    location.reload();
  } catch (e) { $("#loginerr").innerHTML = errBox(e); }
}
$("#zip").oninput = () => { $("#zip").dataset.touched = "1"; };

// what this caregiver may do with this pet
function applyRole() {
  const edit = can("editor");
  $("#recorder").classList.toggle("hidden", !edit);
  $("#readonly").classList.toggle("hidden", edit);
  $("#readonly").textContent = !PET ? "Add a pet or join one on Home first."
    : `You can see ${PET.name}'s record but not add to it (${PET.role}). Ask the owner for editor access.`;
  $("#mkreport").disabled = !edit;
  $("#mkreport").title = edit ? "" : "Viewers can open reports but not build them";
}

// ---------- 01 home ----------
function attrs(a) {
  return Object.entries(a).filter(([, v]) => typeof v !== "object").map(([k, v]) => `<span class="tag">${esc(k)}: ${esc(v)}</span>`).join("");
}
// retries while the stack is still coming up, so an early page load does not leave a blank app
async function loadHome(attempt = 0) {
  try {
    await loadMe();
    if (!PET) {
      $("#profile").innerHTML = `<b>Hi ${esc(ME.user.display_name)}, no pets yet.</b><br><span class="muted">Add your pet below, or join one with the code its owner gave you.</span>`;
      $("#carers").classList.add("hidden"); $("#tlhead").classList.add("hidden"); $("#timeline").innerHTML = "";
      $("#addbox").open = true;
      loadConditions();
      return;
    }
    $("#tlhead").classList.remove("hidden");
    const d = await api(P());
    const p = d.pet;
    $("#profile").innerHTML = `<b>${esc(p.name)}</b> - ${esc(p.breed || p.species)}${p.sex ? ", " + esc(p.sex) : ""}<br>
      <span class="muted">Condition:</span> ${p.conditions.map((c) => esc(c.name)).join(", ") || "none recorded"}<br>
      ${p.care_plan?.length ? `<span class="muted">Care plan:</span> ${p.care_plan.map(esc).join("; ")}<br>` : ""}
      <span class="muted">Signed in as</span> ${esc(ME.user.display_name)} ${roleTag(d.role)}${d.relation && d.relation !== d.role ? ` <span class="muted small">${esc(d.relation)}</span>` : ""}`;
    renderCarers(d.caregivers);
    const tl = await api(P("/timeline?limit=30"));
    $("#timeline").innerHTML = tl.map((e) => `<div class="ev ${e.uncertain_fields.length ? "unc" : ""}">
      <b>${esc(e.event_type)}</b> <span class="muted small">${e.time_certainty === "day" ? new Date(e.occurred_start).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) : fmt(e.occurred_start)} (${esc(e.time_certainty)}) v${e.current_version}</span><br>
      ${attrs(e.attributes)} ${e.uncertain_fields.length ? '<span class="tag">uncertain: ' + esc(e.uncertain_fields.join(",")) + "</span>" : ""}
      <div class="small muted">evidence: ${e.evidence.map((x) => `<a class="cite" data-mid="${esc(x.message_id)}" data-rel="${esc(x.relation)}">${esc(x.message_id)}</a> ${esc(x.author)} (${esc(x.relation)})`).join(", ")}</div></div>`).join("") || "<p class='muted'>No events yet.</p>";
    bindCites();
  } catch (e) {
    if (e.status === 401) return;              // not signed in: the sign-in page is showing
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
// ---------- caregivers (Home) ----------
function renderCarers(list) {
  const owner = PET.role === "owner", me = ME.user.user_id;
  const rows = list.map((c) => {
    const until = c.valid_until ? ` <span class="tag ${c.expired ? "expired" : ""}">${c.expired ? "expired" : "until " + day(c.valid_until)}</span>` : "";
    let ctl = "";
    if (owner && c.role !== "owner") {
      ctl = `<select data-role="${esc(c.user_id)}">${["editor", "viewer"].map((r) => `<option ${r === c.role ? "selected" : ""}>${r}</option>`).join("")}</select>
             <button class="ghost" data-rm="${esc(c.user_id)}">Remove</button>`;
    } else if (c.user_id === me && c.role !== "owner") {
      ctl = `<button class="ghost" data-rm="${esc(c.user_id)}">Leave</button>`;
    }
    return `<div class="cg"><span class="name"><b>${esc(c.display_name)}</b>${c.user_id === me ? " (you)" : ""}
      ${c.relation && c.relation !== c.role ? `<span class="muted small">${esc(c.relation)}</span>` : ""}${until}</span>
      ${owner && c.role !== "owner" ? "" : roleTag(c.role)} ${ctl}</div>`;
  }).join("");
  const invite = !owner ? "" : `<details id="invbox"><summary><b>Invite a caregiver</b></summary>
      <div class="row"><select id="invrole"><option value="editor">editor - can record</option><option value="viewer">viewer - read only</option></select>
        <input id="invrel" placeholder="partner, pet sitter..."></div>
      <div class="row"><label class="small muted">Access ends (optional) <input type="date" id="invuntil"></label><button id="invbtn">Create code</button></div>
      <div id="invout"></div><div id="invlist"></div></details>`;
  $("#carers").innerHTML = `<b>Caregivers</b><div>${rows}</div>${invite}`;
  $("#carers").classList.remove("hidden");
  document.querySelectorAll("[data-role]").forEach((s) => s.onchange = async () => {
    try { await api(P(`/caregivers/${encodeURIComponent(s.dataset.role)}`), { method: "PATCH", body: JSON.stringify({ role: s.value }) }); toast("Role updated."); }
    catch (e) { toast(e.message); }
    loadHome();
  });
  document.querySelectorAll("[data-rm]").forEach((b) => b.onclick = () => {
    const self = b.dataset.rm === me;
    if (!confirm(self ? `Stop caring for ${PET.name}? You will lose access to the record.` : "Remove this caregiver? Their notes stay in the record.")) return;
    busy(b, self ? "Leaving" : "Removing", async () => {
      try { await api(P(`/caregivers/${encodeURIComponent(b.dataset.rm)}`), { method: "DELETE" }); } catch (e) { toast(e.message); }
      loadHome();
    });
  });
  if (owner) {
    $("#invbtn").onclick = () => busy($("#invbtn"), "Creating", async () => {
      const until = $("#invuntil").value;
      try {
        const r = await api(P("/invites"), { method: "POST", body: JSON.stringify({
          role: $("#invrole").value, relation: $("#invrel").value.trim() || null,
          access_until: until ? new Date(until + "T23:59:59").toISOString() : null }) });
        $("#invout").innerHTML = `<p>Give this code to the ${esc(r.relation || r.role)}. It works once, until ${fmt(r.expires_at)}:</p><div class="code">${esc(r.code)}</div>`;
        loadInvites();
      } catch (e) { $("#invout").innerHTML = errBox(e); }
    });
    $("#invbox").ontoggle = () => $("#invbox").open && loadInvites();
  }
}
async function loadInvites() {
  try {
    const inv = await api(P("/invites"));
    $("#invlist").innerHTML = inv.length ? `<div class="small muted">Open codes:</div>` + inv.map((i) => `<div class="cg small"><span class="name">${esc(i.role)}${i.relation ? " - " + esc(i.relation) : ""}, expires ${fmt(i.expires_at)}</span><button class="ghost" data-revoke="${esc(i.invite_id)}">Cancel</button></div>`).join("") : "";
    document.querySelectorAll("[data-revoke]").forEach((b) => b.onclick = () => busy(b, "Cancelling", async () => {
      try { await api(P(`/invites/${b.dataset.revoke}`), { method: "DELETE" }); } catch (e) { toast(e.message); }
      loadInvites();
    }));
  } catch (e) { $("#invlist").innerHTML = errBox(e); }
}
$("#joinbtn").onclick = () => busy($("#joinbtn"), "Joining", async () => {
  const code = $("#joincode").value.trim(); if (!code) return;
  try {
    const r = await api("/api/invites/accept", { method: "POST", body: JSON.stringify({ code }) });
    $("#joincode").value = ""; $("#joinbox").open = false;
    remember(PET_KEY, r.pet_id);
    toast(`You now care for ${r.name} as ${r.role}.`);
    loadHome();
  } catch (e) { toast(e.message); }
});
async function loadConditions() {
  if ($("#newconds").dataset.loaded) return;
  try {
    const cs = await api("/api/conditions");
    $("#newconds").innerHTML = `<div class="muted">Conditions</div>` + cs.map((c) => `<label><input type="checkbox" value="${esc(c.code)}">${esc(c.name)}</label>`).join("");
    $("#newconds").dataset.loaded = "1";
  } catch (e) { $("#newconds").innerHTML = errBox(e); }
}
$("#addbox").ontoggle = () => $("#addbox").open && loadConditions();
$("#addpet").onclick = () => busy($("#addpet"), "Adding", async () => {
  const name = $("#newname").value.trim(); if (!name) { toast("Give the pet a name."); return; }
  try {
    const r = await api("/api/pets", { method: "POST", body: JSON.stringify({
      name, breed: $("#newbreed").value.trim() || null, birth_date: $("#newborn").value || null,
      condition_codes: [...document.querySelectorAll("#newconds input:checked")].map((x) => x.value) }) });
    ["#newname", "#newbreed", "#newborn"].forEach((k) => { $(k).value = ""; });
    document.querySelectorAll("#newconds input").forEach((x) => { x.checked = false; });
    $("#addbox").open = false;
    remember(PET_KEY, r.pet_id);
    loadHome();
  } catch (e) { toast(e.message); }
});

function bindCites() {
  document.querySelectorAll("[data-mid]").forEach((a) => a.onclick = () => showEvidence(a.dataset.mid, a.dataset.rel));
}
// evidence dialog: the transcript behind a citation; audio only when the note was recorded
const evidence = $("#evidence");
let evAudio = null;
evidence.onclose = () => { evAudio?.pause(); evAudio = null; };
async function showEvidence(mid, relation) {
  let m;
  try { m = await api(P(`/messages/${encodeURIComponent(mid)}`)); } catch { m = null; }
  evidence.innerHTML = !m ? `<p>Message ${esc(mid)} not found.</p><div class="row"><button id="evclose">Close</button></div>` : `
    <b>${esc(m.author)}</b>${m.relation ? ` <span class="muted small">${esc(m.relation)}</span>` : ""} <span class="muted small">${esc(m.message_id)} · ${fmt(m.submitted_at)} · ${m.modality === "audio" ? "voice note" : "typed note"}${relation ? " · " + esc(relation) : ""}</span>
    ${m.reply_to ? `<div class="small muted">answering ${esc(m.reply_to)}: "${esc(m.reply_to_transcript)}"</div>` : ""}
    <blockquote>${esc(m.transcript)}</blockquote>
    <div class="row">${m.has_audio ? '<button id="evplay" class="ghost">Play voice note</button>' : ""}<button id="evclose">Close</button></div>`;
  $("#evclose").onclick = () => evidence.close();
  if (m?.has_audio) $("#evplay").onclick = () => {
    evAudio?.pause();
    evAudio = new Audio(P(`/messages/${encodeURIComponent(mid)}/audio`));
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
  if (!can("editor")) return;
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
      try { showAgent(await api(P("/observations/audio"), { method: "POST", body: fd, timeout: 60000 })); }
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
  const text = $("#typed").value.trim(); if (!text || !can("editor")) return;
  $("#typed").value = "";
  try { showAgent(await api(P("/observations/text"), { method: "POST", body: JSON.stringify({ text, reply_to: replyTo }), timeout: 60000 })); }
  catch (e) { $("#typed").value = text; $("#agentout").innerHTML = errBox(e); }
});
function showAgent(r) {
  replyTo = null; $("#micstate").textContent = "Hold to record";
  let h = `<div class="card"><div class="muted small">You said</div>"${esc(r.transcript)}"<hr>`;
  if (r.status === "query") h += `<pre>${esc(r.answer.text)}</pre>`;
  if (r.status === "wrong_pet") {
    // held, not processed: the caregiver picks the pet it is about
    h += `<div>${esc(r.question)}</div><div class="row">${r.options.map((o) =>
      `<button class="ghost" data-route="${esc(o.choice)}">${esc(o.label)}</button>`).join("")}</div>`;
  }
  for (const it of r.items || []) {
    h += `<div><span class="tag">${esc(it.decision)}</span>`;
    if (it.decision === "clarify") { h += esc(it.question) + " <i class='muted'>(answer by recording or typing now)</i>"; replyTo = r.message_id; }
    else if (it.question) h += esc(it.question);
    else if (it.candidate) h += `${esc(it.candidate.event_type)} ${attrs(it.candidate.attributes)}`;
    else if (it.event_id) h += `saved to ${esc(it.event_id)}`;
    h += "</div>";
  }
  $("#agentout").innerHTML = h + "</div>";
  if (r.status === "wrong_pet") bindRoute(r);
  loadPending();
}
function bindRoute(r) {
  document.querySelectorAll("[data-route]").forEach((b) => b.onclick = () => busy(b, "Saving", async () => {
    const move = b.dataset.route === "other_pet";
    try {
      const res = await api(P(`/messages/${encodeURIComponent(r.message_id)}/process`), {
        method: "POST", body: JSON.stringify(move ? { to_pet_id: r.other_pet.pet_id } : {}), timeout: 60000 });
      if (move) {   // follow the note to the pet it is about
        PET = ME.pets.find((p) => p.pet_id === res.pet_id) || PET;
        remember(PET_KEY, PET.pet_id);
        $("#petsel").value = PET.pet_id;
        applyRole();
      }
      showAgent(res);
    } catch (e) { toast(e.message); }
  }));
}
async function loadPending() {
  try {
    if (!PET) { $("#pending").innerHTML = ""; return; }
    const ps = await api(P("/pending"));
    // mine first: what this caregiver can act on, then what is waiting for someone else
    ps.sort((a, b) => b.can_resolve - a.can_resolve);
    $("#pending").innerHTML = ps.map((p) => `<div class="card pend"><span class="tag">${esc(p.kind)}</span>${p.decision && p.decision !== p.kind ? ` <span class="tag">${esc(p.decision)}</span>` : ""}
      <div class="small muted"><b>${esc(p.author)}</b>: "${esc(p.transcript)}"</div>
      <div>${esc(p.question || (p.candidate.event_type + " - " + JSON.stringify(p.candidate.attributes)))}</div>
      ${p.can_resolve
        ? `<div class="row">${(p.options || []).map((o) => `<button class="ghost" data-pid="${p.pending_id}" data-choice="${esc(o)}">${esc(o.replace("_", " "))}</button>`).join("")}</div>`
        : `<div class="small muted">Waiting for ${esc(p.assignee_names?.join(" or ") || (p.author_id === ME.user.user_id ? "the owner" : p.author))}.</div>`}</div>`).join("") || "<p class='muted'>Nothing pending.</p>";
    document.querySelectorAll("[data-pid]").forEach((b) => b.onclick = () => busy(b, "Saving", async () => {
      try {
        const res = await api(P(`/pending/${b.dataset.pid}`), { method: "POST", body: JSON.stringify({ choice: b.dataset.choice }) });
        if (res.redecided_from) toast("Someone else logged this in the meantime - your note was added to their entry.");
      } catch (e) { toast(e.message); }
      loadPending();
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
  if (!can("editor")) return;
  if (!$("#rfrom").value || !$("#rto").value) { toast("Pick both a start and an end date."); return; }
  $("#reportout").innerHTML = `<span class="spin"></span>Building the report...`;
  try {
    const r = await api(P("/reports"), { method: "POST", body: JSON.stringify({ start: $("#rfrom").value, end: $("#rto").value }), timeout: 60000 });
    const html = esc(r.markdown)
      .replace(/^### (.*)$/gm, "<h3>$1</h3>").replace(/^## (.*)$/gm, "<h2>$1</h2>").replace(/^# (.*)$/gm, "<h1>$1</h1>")
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(?<!\w)_(.+?)_(?!\w)/g, "<i>$1</i>").replace(/^- (.*)$/gm, "&bull; $1")
      .replace(/\[(m[\w-]+)\]/g, '<a class="cite" data-mid="$1">[$1]</a>').replace(/\n/g, "<br>");
    $("#reportout").innerHTML = html + `<div class="row"><a href="${P(`/reports/${r.report_id}.pdf`)}"><button>Export PDF</button></a></div>`;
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

// Home first: it loads ME and PET, which every other tab needs
openTab("home", { load: false });
loadHome().then(() => { const t = recall(TAB_KEY); if (t && t !== "home") openTab(t); });
