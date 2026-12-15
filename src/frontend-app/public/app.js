// BetterPaws - vanilla JS client: one caregiver at a time, many pets, role-based access.
// Layout follows the proposal's mock (docs/screenshots/mockup.png): five tabs, phone-width column.
const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
// pure helpers live in lib.js (loaded first) so the Node unit tests can run them
const { esc, fmt, apiErrorMessage, networkErrorMessage, errBox, canRole, answerHtml, clampRange,
        initials, ageText, humanize, whyLabel, parseReport, citeOrder, numberCites, whenLabel, shortDate, relTime,
        petHue, petInitial, speciesIcon, photosFor, isPhotoNote,
        evidenceLabel, newsTopic, newsTags, nothingRecorded, featuredDemo,
        reportRangeError, reportPeriodLabel, monthJump, yearPageStart,
        formatSex, parseSex, fixedLabel, sexLabel,
        CONDITION_CATALOG, BREED_CATALOG, matchOption, searchOptions, conditionChoices, addChoice, conditionPayload,
        chatLayout, chatFullTime } = BP;

// ---------- icons (inline SVG, no icon library) ----------
const ICON_PATHS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0"/><path d="M12 18v4"/>',
  doc: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h6"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
  people: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.2a5 5 0 0 1 5.5 4.8"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  paw: '<g fill="currentColor" stroke="none"><ellipse cx="5.6" cy="10.5" rx="2.2" ry="2.8"/><ellipse cx="18.4" cy="10.5" rx="2.2" ry="2.8"/><ellipse cx="9.3" cy="5.6" rx="2.2" ry="2.9"/><ellipse cx="14.7" cy="5.6" rx="2.2" ry="2.9"/><path d="M12 11.5c-3.2 0-6 3.6-6 6.3 0 1.8 1.4 2.7 3 2.7 1.2 0 2-.6 3-.6s1.8.6 3 .6c1.6 0 3-.9 3-2.7 0-2.7-2.8-6.3-6-6.3z"/></g>',
  chevL: '<path d="m15 18-6-6 6-6"/>', chevR: '<path d="m9 18 6-6-6-6"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  userplus: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0"/><path d="M19 8v6M16 11h6"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>',
  check: '<path d="m5 12 5 5 9-10"/>', help: '<path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 2.5-3 4.5"/><path d="M12 18h.01"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-5M12 8h.01"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
  send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  pin: '<path d="M12 22s7-6.2 7-12a7 7 0 0 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>',
  more: '<circle cx="12" cy="5" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="19" r="1.4" fill="currentColor"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  news: '<path d="M4 4h13v16H6a2 2 0 0 1-2-2z"/><path d="M17 8h3v10a2 2 0 0 1-2 2"/><path d="M8 8h5M8 12h5M8 16h3"/>',
  play: '<path d="M6 4l14 8-14 8z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  chevD: '<path d="m6 9 6 6 6-6"/>',
  pencil: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m14 6 4 4"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  calendar: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6"/><path d="M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  cat: '<path d="M5 20v-9l-1-7 5 3h6l5-3-1 7v9z"/><path d="M9.5 13h.01M14.5 13h.01"/><path d="M11 16.5h2"/>',
  dog: '<path d="M6 9 3 6l1 8 2 1"/><path d="m18 9 3-3-1 8-2 1"/><path d="M6 9a6 6 0 0 1 12 0v6a5 5 0 0 1-12 0z"/><path d="M10 12h.01M14 12h.01"/><path d="M11 16h2"/>',
  external: '<path d="M14 4h6v6"/><path d="M20 4 10 14"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
  download: '<path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  // the logo's mark: sage toe beans and a coral heart for the pad (filled, not stroked)
  pawheart: '<g stroke="none"><circle cx="5.6" cy="9.4" r="2.2" style="fill:var(--primary)"/><circle cx="9.6" cy="5.6" r="2.3" style="fill:var(--primary)"/>'
    + '<circle cx="14.4" cy="5.6" r="2.3" style="fill:var(--primary)"/><circle cx="18.4" cy="9.4" r="2.2" style="fill:var(--primary)"/>'
    + '<path d="M12 21.5c-4.6-3.1-6.6-5.6-5.6-8 .8-1.9 3.3-2.3 4.6-.4l1 1.3 1-1.3c1.3-1.9 3.8-1.5 4.6.4 1 2.4-1 4.9-5.6 8z" style="fill:var(--accent)"/></g>',
};
const icon = (name) => `<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ""}</svg>`;
// ---------- sheets and pages ----------
// Long content (Saved records, Conversations, Manage Access, Add/Edit pet: dialog.sheet.page) opens as a page
// between the top of the screen and the tab bar; short content (dialog.sheet) as a sheet rising from the top of
// the tab bar. Neither covers the tab bar, so both open non-modally (show(), not showModal(): a modal dialog makes
// the tab bar inert): a dim layer above the tab bar line catches outside taps, Escape closes the top one, a tab
// tap closes them all (openTab). Confirm dialogs, the photo lightbox and the report preview stay modal.
// Every sheet takes the focus itself when it opens: left to the browser, the first focusable element (the close
// or back button) gets it, and a ring on opening reads as a selection. Code that wants a field focused (Join's
// code, Add a pet's name) calls .focus() right after, which still wins.
const sheetStack = [];
const sheetDim = document.createElement("div");
sheetDim.className = "sheet-dim hidden";
document.body.append(sheetDim);
// tablets and desktops (style.css): a page is a panel on the right rather than the whole screen
const WIDE = matchMedia("(min-width: 768px)");
function layoutSheets() {
  sheetStack.forEach((d, i) => { d.style.zIndex = String(40 + i * 2); });
  const top = sheetStack[sheetStack.length - 1];
  // the dim sits just under the topmost sheet; on a phone a page on top needs none (it fills the space above the
  // tab bar), but on a wide screen it is a panel beside the app, so the app behind it is dimmed too
  const dimmed = top && (!top.classList.contains("page") || WIDE.matches);
  sheetDim.classList.toggle("hidden", !dimmed);
  if (dimmed) sheetDim.style.zIndex = String(40 + (sheetStack.length - 1) * 2 - 1);
  document.body.classList.toggle("sheet-open", sheetStack.length > 0);
}
{
  const showModal = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () {
    if (this.classList.contains("sheet")) {
      if (!this.open) this.show();
      if (!sheetStack.includes(this)) sheetStack.push(this);
      layoutSheets();
    } else showModal.call(this);
    if (!this.hasAttribute("tabindex")) this.tabIndex = -1;
    this.focus();
  };
}
$$("dialog.sheet").forEach((d) => d.addEventListener("close", () => {
  const i = sheetStack.indexOf(d);
  if (i >= 0) sheetStack.splice(i, 1);
  layoutSheets();
}));
sheetDim.addEventListener("click", () => sheetStack[sheetStack.length - 1]?.close());
WIDE.addEventListener("change", layoutSheets);      // resizing across the breakpoint with a page open
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && sheetStack.length && !document.querySelector("dialog:modal")) {
    e.preventDefault();
    sheetStack[sheetStack.length - 1].close();
  }
});
// a tab tap leaves every sheet and page (without the "back to Settings" bounce)
function closeSheets() {
  [...sheetStack].reverse().forEach((d) => { d.dataset.back = ""; d.close(); });
}
function paintIcons(root = document) {
  root.querySelectorAll("[data-icon]:not([data-painted])").forEach((el) => {
    el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon));
    if (el.dataset.label) el.insertAdjacentHTML("beforeend", `<span>${esc(el.dataset.label)}</span>`);
    el.dataset.painted = "1";
  });
}
paintIcons();
const avatar = (name, cls = "") => `<span class="av ${cls}" aria-hidden="true">${esc(initials(name))}</span>`;
const pawAvatar = (cls = "") => `<span class="av paw ${cls}" aria-hidden="true">${icon("paw")}</span>`;

// ---------- photos ----------
// Photos stream through the API (GET /api/pets/{pet}/photos/{id}); the browser caches them for a day.
const photoUrl = (id, size = "thumb") => P(`/photos/${encodeURIComponent(id)}?size=${size}`);
const thumbs = (ids, cls = "") => ids?.length ? `<div class="thumbs ${cls}">${ids.map((id) =>
  `<button type="button" class="thumb" data-photo="${esc(id)}" aria-label="Open photo"><img src="${photoUrl(id)}" alt="" loading="lazy"></button>`).join("")}</div>` : "";
// A pet's avatar: its profile photo, else one generated from its name and species (lib.js petHue/petInitial):
// the first letter on a colour fixed by the pet id, with a small cat/dog/paw badge. No request, nothing stored.
const genAvatar = (p, cls = "") => `<span class="av pet ${cls}" style="--hue:var(--pet-${petHue(p.pet_id)})" aria-hidden="true">${esc(petInitial(p.name))}<i class="sp">${icon(speciesIcon(p.species))}</i></span>`;
const petAvatar = (p, cls = "") => p.photo_id
  ? `<img class="av pet photo ${cls}" src="${photoUrl(p.photo_id)}" alt="" data-fallback="${esc(genAvatar(p, cls))}">`
  : genAvatar(p, cls);
// a profile photo that fails to load turns back into the generated avatar
document.addEventListener("error", (e) => {
  const img = e.target;
  if (img instanceof HTMLImageElement && img.dataset.fallback) { img.outerHTML = img.dataset.fallback; }
}, true);
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-photo]");
  if (!t) return;
  e.preventDefault();
  const lb = $("#lightbox");
  lb.innerHTML = `<button class="iconbtn" data-close aria-label="Close photo">${icon("x")}</button>
    <img src="${photoUrl(t.dataset.photo, "full")}" alt="Photo attached to a note">`;
  lb.showModal();
});
$("#lightbox").addEventListener("click", (e) => { if (e.target === e.currentTarget || e.target.tagName === "IMG") e.currentTarget.close(); });

// ---------- network ----------
// Every request has a timeout and every caller handles failure: a dead request must never
// leave the UI blank or stuck on "Loading...".
const api = async (path, { timeout = 25000, includeStatus = true, ...opts } = {}) => {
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
        forgetAccountState();
        location.reload();
      } else showLogin();                       // AUTH_MODE=google and no (or an expired) session
    }
    if (!r.ok) {
      const err = new Error(apiErrorMessage(r.status, await r.text(), includeStatus));
      err.status = r.status;
      throw err;
    }
    return r.status === 204 ? null : await r.json();      // DELETE answers 204 with no body
  } catch (e) {
    const msg = networkErrorMessage(e.name, timeout);
    throw msg ? new Error(msg) : e;
  } finally {
    clearTimeout(timer);
  }
};

// ---------- feedback ----------
// toast(msg) is an error; toast(msg, "ok") a confirmation
function toast(msg, kind = "err") {
  let el = $("#toast");
  if (!el) { el = document.createElement("div"); el.id = "toast"; el.setAttribute("role", "status"); document.body.appendChild(el); }
  el.textContent = msg;
  el.classList.toggle("ok", kind === "ok");
  el.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => el.classList.remove("show"), kind === "ok" ? 3500 : 6000);
}

// one click = one request: the button stays disabled until the request settles
async function busy(btn, label, fn) {
  if (btn.disabled) return;
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spin"></span>${esc(label)}`;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = old; }
}

// a styled confirm(); resolves true/false
function askConfirm(title, text, ok = "Confirm", danger = false) {
  const d = $("#confirmdlg");
  d.innerHTML = `<h2 style="margin:0 0 6px;font-size:18px">${esc(title)}</h2><p class="muted" style="margin:0 0 14px">${esc(text)}</p>
    <div class="row end"><button class="ghost" value="no">Cancel</button><button value="yes" ${danger ? 'style="background:var(--bad)"' : ""}>${esc(ok)}</button></div>`;
  return new Promise((resolve) => {
    d.querySelectorAll("button").forEach((b) => b.onclick = () => { d.close(); resolve(b.value === "yes"); });
    d.oncancel = () => resolve(false);
    d.showModal();
  });
}

// dialogs close on their close / back button; a modal one also on a tap on its backdrop (for sheets and pages,
// which are not modal, a tap on the dialog's own padding must not close it: the dim layer handles outside taps)
$$("dialog").forEach((d) => d.addEventListener("click", (e) => {
  if (e.target.closest("[data-close]") || (e.target === d && d.matches(":modal"))) d.close();
}));
// kebab menus: one open at a time, closed by any outside click
document.addEventListener("click", (e) => {
  const k = e.target.closest("[data-menu]");
  $$(".menu .pop").forEach((p) => { if (!k || p !== k.nextElementSibling) p.classList.add("hidden"); });
  if (k) {
    const pop = k.nextElementSibling;
    pop.classList.toggle("hidden");
    if (!pop.classList.contains("hidden") && pop.closest("#gmsgs")) placeChatMenu(k, pop);
  }
  $$("[data-menu]").forEach((b) => b.setAttribute("aria-expanded", !b.nextElementSibling.classList.contains("hidden")));
});
document.addEventListener("keydown", (e) => {
  const open = e.key === "Escape" && [...$$(".menu .pop")].find((p) => !p.classList.contains("hidden"));
  if (!open) return;
  e.preventDefault(); e.stopPropagation();
  open.classList.add("hidden");
  open.previousElementSibling.setAttribute("aria-expanded", "false");
  open.previousElementSibling.focus();
}, true);
const kebab = (items, label = "More actions") => `<span class="menu"><button class="iconbtn" data-menu aria-haspopup="true" aria-expanded="false" aria-label="${esc(label)}">${icon("more")}</button>
  <span class="pop hidden">${items}</span></span>`;
// Enter sends in every one-line composer
const onEnter = (input, btn) => input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); $(btn).click(); } });

// ---------- tabs ----------
// The open tab survives a refresh. localStorage can be unavailable (private window, blocked site data),
// so every access is guarded and the app falls back to Home.
const TAB_KEY = "betterpaws.tab";
const remember = (k, v) => { try { localStorage.setItem(k, v); } catch { /* not worth telling the user */ } };
const recall = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
// A page load restores the open tab, the open pet and the Ask conversation. They belong to the signed-in caregiver:
// a refresh keeps them, but an account change must not hand them to the next one. Every sign-in, caregiver switch
// and sign-out (and the sign-in page itself) forgets them, with any half-typed text, before the page reloads, so
// the next account opens on Home with its own first pet and no conversation. The reload closes every dialog.
function forgetAccountState() {
  for (const k of [TAB_KEY, PET_KEY, CONV_KEY]) { try { localStorage.removeItem(k); } catch { /* nothing stored */ } }
  for (const id of ["#typed", "#question", "#gsearch"]) { const el = $(id); if (el) el.value = ""; }
}

function openTab(name, { load = true } = {}) {
  closeSheets();
  const btn = document.querySelector(`nav button[data-tab="${name}"]`);
  if (!btn) return openTab("home", { load });
  $$("nav button[data-tab]").forEach((x) => { x.classList.toggle("on", x === btn); x.toggleAttribute("aria-current", x === btn); });
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === name));
  remember(TAB_KEY, name);
  if (name !== "groups") setUrlTab(null);
  else if (!$("#news").classList.contains("hidden")) setUrlTab("newsletter");
  if (load) ({ home: loadHome, record: loadPending, report: loadReportTab, ask: loadAsk, groups: loadGroupsTab })[name]?.();
  applyRole();
  window.scrollTo(0, 0);
}
$$("nav button[data-tab]").forEach((b) => b.onclick = () => openTab(b.dataset.tab));
$$("[data-back]").forEach((b) => b.onclick = () => openTab("home"));
// wider screens: Home's shortcuts and the sidebar's Settings reuse the same navigation and the same sheet
$$("[data-goto]").forEach((b) => b.onclick = () => openTab(b.dataset.goto));
$("#navsettings").onclick = () => $("#settingsbtn").click();

// ---------- who is signed in, which pet ----------
// ME = /api/me (user + every pet they care for, with their role); PET = the pet the app is showing.
// Every pet route is /api/pets/{pet_id}/...; the server checks the role again, the UI only hides what would fail.
const PET_KEY = "betterpaws.pet";
let ME = null, PET = null;
const P = (path = "") => `/api/pets/${encodeURIComponent(PET.pet_id)}${path}`;
const can = (role) => !!PET && canRole(PET.role, role);
const isSharedDemo = () => ME?.auth_mode === "google" && ME.user.is_demo;
// one pill style for every role, a colour per role: owner filled, editor outlined (can record), viewer grey (reads)
const rolePill = (role) => `<span class="pill role-${esc(role)}">${esc(humanize(role))}</span>`;
const day = (iso) => new Date(iso).toLocaleDateString([], { month: "short", day: "numeric" });
const petOptions = () => ME.pets.map((p) => `<option value="${esc(p.pet_id)}" ${p === PET ? "selected" : ""}>${esc(p.name)}${p.role === "owner" ? "" : ` (${esc(p.role)})`}</option>`).join("");

async function loadMe() {
  ME = await api("/api/me");
  PET = ME.pets.find((p) => p.pet_id === recall(PET_KEY)) || ME.pets[0] || null;
  for (const s of ["#petsel", "#petsel2"]) $(s).innerHTML = petOptions();
  $("#petsel").classList.toggle("hidden", !ME.pets.length);
  $("#petpick").classList.toggle("hidden", ME.pets.length < 2);
  syncPetPick();
  setVoiceAvailable(ME.capabilities?.voice !== false);
  if (!$("#zip").dataset.touched) $("#zip").value = ME.user.zip_code || $("#zip").value;
  $("#signout").classList.toggle("hidden", ME.auth_mode !== "google");
  $("#passwordsettings").classList.toggle("hidden", ME.auth_mode !== "google" || ME.user.is_demo);
  $("#openadd").classList.toggle("hidden", isSharedDemo());
  $("#openjoin").classList.toggle("hidden", isSharedDemo());
  $("#whoami").textContent = ME.user.display_name;
  // wide screens: who is signed in, at the foot of the sidebar (above Settings, where it can be changed)
  $("#navwho").innerHTML = `${avatar(ME.user.display_name, "sm")}<span class="nw"><b>${esc(ME.user.display_name)}</b><span>Signed in</span></span>`;
  const userSelect = $("#usersel");
  if (ME.auth_mode === "demo" && !userSelect.options.length) {
    try {
      const choices = featuredDemo(await api("/api/demo/users"));
      if (choices.length) {
        const currentListed = choices.some((u) => u.user_id === ME.user.user_id);
        const placeholder = currentListed ? "" : '<option value="" selected disabled hidden>Switch demo account</option>';
        userSelect.innerHTML = placeholder + choices.map((u) => `<option value="${esc(u.user_id)}" ${u.user_id === ME.user.user_id ? "selected" : ""}>${esc(u.display_name)}</option>`).join("");
        userSelect.classList.remove("hidden");
      }
    } catch { /* no switcher, the default user stays */ }
  }
  $("#whoami").classList.toggle("hidden", userSelect.value === ME.user.user_id);
  applyRole();
}
// Record's switcher shows the current pet the way Home does: avatar, name, chevron
function syncPetPick() {
  if (!PET) return;
  $("#petpickav").innerHTML = petAvatar(PET, "sm");
  $("#petpickname").textContent = PET.name;
  $("#petsel2").value = PET.pet_id;
}
function switchPet(id) {
  PET = ME.pets.find((p) => p.pet_id === id) || PET;
  remember(PET_KEY, PET.pet_id);
  syncPetPick();
  setReply(null);
  clearStaged(true);
  $("#agentout").innerHTML = ""; $("#reportout").innerHTML = REPORT_HINT; $("#rpreview").disabled = true; REPORT = null;
  openTab(document.querySelector("nav button.on")?.dataset.tab ?? "home");
}
document.addEventListener("change", (e) => { if (e.target.matches("#petsel, #petsel2, .js-petsel")) switchPet(e.target.value); });
// The local development switcher uses a cookie so audio and PDF requests carry the same identity.
$("#usersel").onchange = () => {
  if (ME.auth_mode !== "demo") return;
  document.cookie = `bp_user=${encodeURIComponent($("#usersel").value)}; path=/; max-age=31536000; samesite=lax`;
  forgetAccountState();                // another caregiver: start on Home with their own pets
  location.reload();
};
$("#signout").onclick = () => busy($("#signout"), "Signing out", async () => {
  try { await api("/api/auth/logout", { method: "POST" }); } catch (e) { toast(e.message); return; }
  forgetAccountState();
  location.reload();
});
// a sheet takes the focus itself: otherwise the browser rings its first button (the close x) on opening
$("#settingsbtn").onclick = () => { $("#settingssheet").showModal(); $("#settingssheet").focus(); };
$("#openadd").onclick = () => { $("#settingssheet").close(); openPetForm(null, "#settingssheet"); };
$("#openjoin").onclick = () => { $("#settingssheet").close(); openJoin("#settingssheet"); };
function openJoin(back = "") { $("#joinsheet").dataset.back = back; $("#joinsheet").showModal(); $("#joincode").focus(); }
// A sheet opened from Settings goes back to Settings when it is dismissed (x, backdrop, Esc); one that has
// done its job (pet added, pet joined) clears data-back first and leaves the user where the result is.
for (const id of ["#joinsheet", "#petformsheet"]) {
  $(id).addEventListener("close", () => {
    const back = $(id).dataset.back;
    $(id).dataset.back = "";
    if (back && !$(back).open) { $(back).showModal(); $(back).focus(); }
  });
}

// ---------- sign in (AUTH_MODE=google) ----------
// No session: hide the app and show the Google button and email/password form. Google gives the page an ID token,
// the server checks it and answers with an HttpOnly session cookie (this script never holds a lasting
// credential), then the page reloads signed in.
let loginShown = false;
let registering = false;

function setPasswordError(id, message = "") {
  const field = $(id);
  field.textContent = message;
  field.classList.toggle("hidden", !message);
}

function showCredentialError(input, message = "") {
  if (message) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
  setPasswordError(`#${input.getAttribute("aria-describedby")}`, message);
}

function checkCredentials(form, minimumPasswordLength) {
  const { email, password } = form.elements;
  const [local, domain] = email.value.split("@");
  const invalidEmail = !email.validity.valid || local.length > 64 || !domain?.includes(".");
  const passwordLength = [...password.value].length;
  const weakPassword = passwordLength < minimumPasswordLength;
  const longPassword = passwordLength > 128;
  const passwordError = !passwordLength ? "Enter your password."
    : weakPassword ? `Use at least ${minimumPasswordLength} characters.`
      : longPassword ? "Use at most 128 characters." : "";
  showCredentialError(email, invalidEmail ? "Enter a valid email address." : "");
  showCredentialError(password, passwordError);
  return invalidEmail ? email : passwordError ? password : null;
}

for (const [form, error] of [["#passwordlogin", "#passworderr"], ["#passwordsetup", "#setuperr"]]) {
  $(form).addEventListener("input", (e) => {
    showCredentialError(e.target);
    setPasswordError(error);
  });
}

$("#registertoggle").onclick = () => {
  registering = !registering;
  $("#logintitle").textContent = registering ? "Create a BetterPaws account" : "Sign in to BetterPaws";
  $("#passwordsubmit").textContent = registering ? "Create account" : "Sign in";
  $("#registertoggle").textContent = registering ? "Back to sign in" : "Create an account";
  const password = $("#loginpassword");
  password.autocomplete = registering ? "new-password" : "current-password";
  password.minLength = registering ? 15 : 1;
  password.value = "";
  showCredentialError($("#loginemail"));
  showCredentialError(password);
  setPasswordError("#passworderr");
  $("#loginemail").focus();
};

$("#passwordlogin").onsubmit = (e) => {
  e.preventDefault();
  setPasswordError("#passworderr");
  const invalid = checkCredentials(e.currentTarget, registering ? 15 : 1);
  if (invalid) { invalid.focus(); return; }
  return busy($("#passwordsubmit"), registering ? "Creating account" : "Signing in", async () => {
    $("#registertoggle").disabled = true;
    try {
      await api(registering ? "/api/auth/register" : "/api/auth/password", {
        method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(e.target))), includeStatus: false,
      });
      forgetAccountState();
      location.reload();
    } catch (err) {
      setPasswordError("#passworderr", err.message);
    } finally {
      $("#registertoggle").disabled = false;
    }
  });
};

function showPasswordStatus(email, canAdd) {
  $("#passwordstatus").textContent = email ? `Sign-in email: ${email}` : "";
  $("#passwordsetup").classList.toggle("hidden", !!email || !canAdd);
}

$("#passwordsettings").ontoggle = async (e) => {
  if (!e.target.open) return;
  $("#passwordstatus").textContent = "Loading sign-in settings…";
  try {
    const state = await api("/api/auth/password", { includeStatus: false });
    showPasswordStatus(state.email, state.can_add);
  } catch (err) { $("#passwordstatus").textContent = err.message; }
};

$("#settingssheet").addEventListener("close", () => {
  $("#passwordsettings").open = false;
  $("#passwordsetup").reset();
  $("#passwordsetup").classList.add("hidden");
  showCredentialError($("#setupemail"));
  showCredentialError($("#setuppassword"));
  setPasswordError("#setuperr");
});

$("#passwordsetup").onsubmit = (e) => {
  e.preventDefault();
  setPasswordError("#setuperr");
  const invalid = checkCredentials(e.currentTarget, 15);
  if (invalid) { invalid.focus(); return; }
  return busy($("#setupsubmit"), "Adding password", async () => {
    try {
      const saved = await api("/api/auth/password", {
        method: "PUT", body: JSON.stringify(Object.fromEntries(new FormData(e.target))), includeStatus: false,
      });
      e.target.reset();
      showPasswordStatus(saved.email, false);
      toast("Password added.", "ok");
    } catch (err) { setPasswordError("#setuperr", err.message); }
  });
};

async function showLogin() {
  if (loginShown) return;
  loginShown = true;
  forgetAccountState();                // nobody is signed in: whoever signs in next starts on Home
  document.body.classList.add("signedout");
  $("#login").classList.remove("hidden");
  let cfg;
  try { cfg = await api("/api/auth/config", { includeStatus: false }); }
  catch (e) { setPasswordError("#loginloaderr", e.message); return; }
  $("#passwordlogin").classList.toggle("hidden", cfg.mode !== "google");
  if (cfg.google_client_id) {
    $("#googlelogin").classList.remove("hidden");
    const s = document.createElement("script");
    s.src = "https://accounts.google.com/gsi/client";
    s.async = true;
    s.onload = () => {
      google.accounts.id.initialize({ client_id: cfg.google_client_id, callback: signedInWithGoogle, ux_mode: "popup" });
      const button = $("#gbtn");
      google.accounts.id.renderButton(button, {
        theme: "outline", size: "large", text: "continue_with", shape: "pill",
        width: String(Math.min(400, button.clientWidth)),   // as wide as the fields above it (Google allows 400 px at most)
      });
    };
    s.onerror = () => setPasswordError("#loginerr", "Google sign-in could not load.");
    document.head.appendChild(s);
  }
}

async function signedInWithGoogle(resp) {
  try {
    await api("/api/auth/google", { method: "POST", body: JSON.stringify({ credential: resp.credential }), includeStatus: false });
    forgetAccountState();
    location.reload();
  } catch (e) { setPasswordError("#loginerr", e.message); }
}

// No pet yet: say why the screen is empty and offer the two ways to get one (the same as Home's)
const noPetHtml = (msg) => `<div>${esc(msg)}</div><div class="row nopet-actions"><button type="button" data-addpet>Add a pet</button>
  <button type="button" class="ghost" data-joinpet>Join with a code</button></div>`;
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-addpet]")) openPetForm();
  else if (e.target.closest("[data-joinpet]")) openJoin();
});
// what this caregiver may do with this pet (Owner: everything; Editor: record, confirm, correct; Viewer: read only)
function applyRole() {
  const edit = can("editor");
  $("#report .daterow").classList.toggle("hidden", !PET || (isSharedDemo() && !edit));
  $("#rpreview").classList.toggle("hidden", !PET || (isSharedDemo() && !edit));
  $("#recorder").classList.toggle("off", !edit);
  $("#mic").disabled = !edit || !voiceOn;
  $("#typed").disabled = $("#sendtext").disabled = $("#addphoto").disabled = !edit;
  $("#readonly").classList.toggle("hidden", edit);
  if (PET) $("#readonly").textContent = `You can see ${PET.name}'s record but not add to it (${PET.role}). Ask the owner for editor access.`;
  else $("#readonly").innerHTML = isSharedDemo() ? "No demo cases are available."
    : noPetHtml("Add a pet, or join one with the code its owner gave you, to start recording.");
  $("#mkreport").disabled = !edit;
  $("#mkreport").title = edit ? "" : "Viewers can open reports but not build them";
  $("#accessbtn").classList.toggle("hidden", !PET);
}

// ---------- 01 home & pet profile ----------
let CARERS = [];
// profile photo: tap the avatar. No photo yet -> straight to the file picker; otherwise change or remove.
function petPhotoMenu(p) {
  if (!p.photo_id) { $("#petphotoin").click(); return; }
  // an action sheet: the photo large, then one full-width row per action; removing takes a second tap
  const dlg = $("#petphotosheet");
  dlg.innerHTML = `<div class="ppsheet">
      <img class="pphoto" src="${photoUrl(p.photo_id, "full")}" alt="${esc(p.name)}'s photo">
      <h2>${esc(p.name)}'s photo</h2>
      <div class="ppactions">
        <button type="button" id="pp_change" class="rowbtn white">${icon("camera")}<span class="grow">Choose a new photo</span></button>
        <button type="button" id="pp_remove" class="rowbtn white danger">${icon("trash")}<span class="grow">Remove photo</span></button>
      </div>
      <button type="button" id="pp_cancel" class="plain block">Cancel</button>
    </div>`;
  dlg.showModal();
  dlg.focus();         // not the first button: a focus ring on "Choose a new photo" read as a selection
  $("#pp_cancel").onclick = () => dlg.close();
  $("#pp_change").onclick = () => { dlg.close(); $("#petphotoin").click(); };
  $("#pp_remove").onclick = () => {
    const b = $("#pp_remove");
    if (!b.classList.contains("armed")) {
      b.classList.add("armed");
      b.querySelector(".grow").textContent = `Tap again to remove ${p.name}'s photo`;
      return;
    }
    busy(b, "Removing", async () => {
      try { await api(P("/photo"), { method: "DELETE" }); PET.photo_id = null; dlg.close(); loadHome(); }
      catch (e) { toast(e.message); }
    });
  };
}
async function uploadPetPhoto(file, petId = PET.pet_id) {
  const fd = new FormData(); fd.append("file", file, file.name);
  return api(`/api/pets/${encodeURIComponent(petId)}/photo`, { method: "POST", body: fd, timeout: 60000 });
}
$("#petphotoin").onchange = async () => {
  const f = $("#petphotoin").files[0]; $("#petphotoin").value = "";
  if (!f || !PET) return;
  $("#petphotobtn")?.classList.add("uploading");
  try { const r = await uploadPetPhoto(f); PET.photo_id = r.photo_id; toast("Photo updated.", "ok"); }
  catch (e) { toast(e.message); }
  loadHome();
};
// retries while the stack is still coming up, so an early page load does not leave a blank app
async function loadHome(attempt = 0) {
  try {
    await loadMe();
    $("#homegreet").textContent = `Hi, ${ME.user.display_name}`;
    $("#homesub").textContent = PET ? `${PET.name}'s shared care record`
      : isSharedDemo() ? "Demo cases" : "Add a pet to start a shared care record";
    if (!PET) {
      $("#teamwrap").classList.add("hidden");
      if (isSharedDemo()) {
        $("#profile").innerHTML = '<div class="empty">No demo cases are available.</div>';
        return;
      }
      $("#profile").innerHTML = `<div class="profile">${pawAvatar("lg")}<div><b class="pname"><span class="phone-only">Hi ${esc(ME.user.display_name)}</span><span class="wide-only">Add your first pet</span></b>
        <div class="meta">No pets yet. Add your pet, or join one with the code its owner gave you.</div></div></div>
        <div class="row" style="margin-top:12px"><button id="homeadd">Add a pet</button><button id="homejoin" class="ghost">Join with a code</button></div>`;
      $("#homeadd").onclick = () => openPetForm();
      $("#homejoin").onclick = () => openJoin();
      return;
    }
    const d = await api(P());
    const p = d.pet;
    const age = ageText(p.birth_date);
    // with several pets the name itself is the switcher (a native select laid over it opens the phone's picker)
    const name = ME.pets.length > 1
      ? `<label class="pnamesel" title="Switch pet"><b class="pname">${esc(p.name)}</b>${icon("chevD")}<select class="js-petsel" aria-label="Switch pet">${petOptions()}</select></label>`
      : `<b class="pname">${esc(p.name)}</b>`;
    // a shared demo household (d.protected): every visitor uses it, so its details, photo and care team stay as
    // seeded; recording, reports, Ask and groups work as usual. The API enforces this; the app only stops offering it.
    const locked = !!d.protected;
    const editDetails = d.role === "owner" && !locked;
    const editPhoto = can("editor") && !locked;
    const av = editPhoto
      ? `<button type="button" class="avbtn" id="petphotobtn" aria-label="${p.photo_id ? "Change or remove" : "Add"} ${esc(p.name)}'s photo">${petAvatar(p, "lg")}<span class="cam">${icon("camera")}</span></button>`
      : petAvatar(p, "lg");
    $("#profile").innerHTML = `<div class="profile">${av}<div style="flex:1;min-width:0">
        ${name}
        ${age ? `<div class="meta">Age: <b>${esc(age)}</b></div>` : ""}
        <div class="meta">Condition: <b>${p.conditions.map((c) => esc(c.name)).join(", ") || "none recorded"}</b></div>
        <div class="meta tiny">${esc(humanize(p.breed || p.species))}${p.sex ? " · " + esc(sexLabel(p.sex)) : ""}</div>
        ${p.care_plan?.length ? `<div class="meta tiny">Care plan: ${p.care_plan.map(esc).join("; ")}</div>`
          : editDetails ? `<div class="meta tiny"><a href="#" id="addplan">Add the vet's care plan</a></div>` : ""}
        ${locked ? `<div class="meta tiny muted demolock">${icon("info")}Shared demo pet: its details, photo and care team stay as set up for every visitor.</div>` : ""}
      </div>${editDetails ? `<button type="button" class="iconbtn editpet" id="editpet" aria-label="Edit ${esc(p.name)}'s details" title="Edit details">${icon("pencil")}</button>` : ""}</div>
      <hr class="divider">
      <div class="signed">${icon("user")}<span class="grow">Signed in as <b>${esc(ME.user.display_name)}</b>${d.relation && d.relation !== d.role ? ` <span class="muted small">(${esc(d.relation)})</span>` : ""}</span>${rolePill(d.role)}</div>`;
    if (editPhoto) $("#petphotobtn").onclick = () => petPhotoMenu(p);
    if (editDetails) {
      $("#editpet").onclick = () => openPetForm(p);
      $("#addplan")?.addEventListener("click", (e) => { e.preventDefault(); openPetForm(p); setTimeout(() => $("#pf_plan").focus(), 50); });
    }
    CARERS = d.caregivers;
    renderCarers();
    if ($("#accesssheet").open) renderAccess();
  } catch (e) {
    if (e.status === 401) return;              // not signed in: the sign-in page is showing
    if (attempt < 5) {   // the api container may still be starting
      $("#profile").innerHTML = `<span class="spin"></span>Starting up... (${attempt + 1}/5)`;
      setTimeout(() => loadHome(attempt + 1), 2000);
      return;
    }
    $("#profile").innerHTML = errBox(e, "retryhome");
    $("#teamwrap").classList.add("hidden");
    $("#retryhome").onclick = () => loadHome();
  }
}

// Everyone's role is a pill, the owner's too, so the list reads the same for every row. Changing it is never one
// tap on the list (an inline select was easy to hit while scrolling): the owner taps a row, which opens
// #carersheet with the role, how long the access lasts, the relation and Remove.
const roleCtl = (c) => (c.expired ? `<span class="pill bad role-expired">Expired</span>` : rolePill(c.role));
const canManage = (c) => PET?.role === "owner" && c.role !== "owner" && !(isSharedDemo() && c.shared_demo)
  && !c.protected;                                                              // c.protected: seeded demo member
const isMe = (c) => c.user_id === ME.user.user_id;
const canOpen = (c) => canManage(c) || (!isSharedDemo() && isMe(c) && c.role !== "owner")  // your own access: see it, leave
  || (c.protected && PET?.role === "owner" && c.role !== "owner");               // a demo member: why it is fixed
const carerName = (c) => {
  const rel = c.relation && c.relation !== c.role ? esc(c.relation) : "";
  const access = !c.valid_until ? "" : c.expired ? `${esc(humanize(c.role))} access ended ${day(c.valid_until)}` : `until ${day(c.valid_until)}`;
  return `<div class="name">${esc(c.display_name)}${c.user_id === ME.user.user_id ? ' <span class="muted">(you)</span>' : ""}</div>
  <div class="tiny ${c.expired ? "" : "muted"}" ${c.expired ? 'style="color:var(--bad)"' : ""}>${[rel, access].filter(Boolean).join(" · ")}</div>`;
};
// Home's Care team only shows who cares for the pet; people are managed in one place, the Manage Access sheet,
// whose rows open #carersheet (manage = true). Two lists opening the same sheet read as two ways to do one thing.
// In Manage Access every row has the same columns for everyone: a chevron when the row opens, the same space
// when it does not, so the pills line up whoever is looking.
const carerRow = (c, { avCls = "", manage = false } = {}) => manage && canOpen(c)
  ? `<button type="button" class="li tap ${c.expired ? "expired" : ""}" data-carer="${esc(c.user_id)}" aria-label="${isMe(c) ? "Your access" : `Manage ${esc(c.display_name)}'s access`}">${avatar(c.display_name, avCls)}<div class="grow">${carerName(c)}</div>${roleCtl(c)}${icon("chevR")}</button>`
  : `<div class="li ${c.expired ? "expired" : ""}">${avatar(c.display_name, avCls)}<div class="grow">${carerName(c)}</div>${roleCtl(c)}${manage ? '<span class="chevspace"></span>' : ""}</div>`;

// ---------- one caregiver, managed by the owner (#carersheet) ----------
// PATCH /caregivers/{id} takes role, relation and valid_until (null = no end date); DELETE removes the person.
const localDate = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const inDays = (n) => localDate(new Date(Date.now() + n * 864e5));
function openCarer(uid) {
  const c = CARERS.find((x) => x.user_id === uid);
  if (!c || !canOpen(c)) return;
  if (!canManage(c)) { openMyAccess(c); return; }      // your own access, or a seeded demo member (read only)
  const dlg = $("#carersheet");
  const ends = c.valid_until && !c.expired ? localDate(new Date(c.valid_until)) : "";
  const until = c.expired ? inDays(30) : ends;                // renewing: a month from today to start from
  const roleOpt = (r, what) => `<label class="opt"><input type="radio" name="cs_role" value="${r}" ${c.role === r ? "checked" : ""}>
      <span><b>${humanize(r)}</b><small>${what}</small></span></label>`;
  dlg.innerHTML = `<div class="shead"><h2 id="cs_title">${c.expired ? "Renew access" : "Manage access"}</h2><button class="iconbtn" data-close aria-label="Close">${icon("x")}</button></div>
    <div class="cs_who">${avatar(c.display_name)}<div><div class="name">${esc(c.display_name)}</div>
      <div class="tiny ${c.expired ? "" : "muted"}" ${c.expired ? 'style="color:var(--bad)"' : ""}>${c.expired ? `Access ended ${day(c.valid_until)}` : c.valid_until ? `Access until ${day(c.valid_until)}` : "Access with no end date"}</div></div></div>
    <div class="field">Role</div>
    <div class="choice">${roleOpt("editor", "Records notes and builds reports")}${roleOpt("viewer", "Reads the record only")}</div>
    <div class="field">Access</div>
    <div class="choice">
      <label class="opt"><input type="radio" name="cs_until" value="none" ${until ? "" : "checked"}><span><b>No end date</b></span></label>
      <label class="opt"><input type="radio" name="cs_until" value="date" ${until ? "checked" : ""}><span><b>Until a date</b>
        <span class="cs_dates"><input type="date" id="cs_date" min="${today()}" value="${until || inDays(30)}" aria-label="Access ends on">
        <span class="cs_presets"><button type="button" class="chip" data-days="7">1 week</button><button type="button" class="chip" data-days="30">1 month</button><button type="button" class="chip" data-days="90">3 months</button></span></span></span></label>
    </div>
    <label class="field" for="cs_rel">Relation (optional)</label><input id="cs_rel" maxlength="60" placeholder="partner, pet sitter..." value="${esc(c.relation && c.relation !== c.role ? c.relation : "")}">
    <div id="cs_err"></div>
    <button type="button" id="cs_save" class="block" style="margin-top:14px">${c.expired ? "Renew access" : "Save"}</button>
    <button type="button" id="cs_remove" class="rowbtn white danger" style="margin-top:8px">${icon("trash")}<span class="grow">Remove from care team</span></button>`;
  const pickDate = () => { $('#carersheet input[name=cs_until][value=date]').checked = true; };
  $("#cs_date").addEventListener("input", pickDate);
  dlg.querySelectorAll("[data-days]").forEach((b) => { b.onclick = (e) => { e.preventDefault(); $("#cs_date").value = inDays(+b.dataset.days); pickDate(); }; });
  $("#cs_save").onclick = () => busy($("#cs_save"), "Saving", async () => {
    const role = dlg.querySelector("input[name=cs_role]:checked").value;
    const dated = dlg.querySelector("input[name=cs_until]:checked").value === "date";
    const d = $("#cs_date").value;
    if (dated && (!d || d < today())) { $("#cs_err").innerHTML = `<div class="err small">Pick an end date from today on.</div>`; return; }
    try {
      await api(P(`/caregivers/${encodeURIComponent(uid)}`), { method: "PATCH", body: JSON.stringify({
        role, relation: $("#cs_rel").value.trim() || null, valid_until: dated ? new Date(`${d}T23:59:59`).toISOString() : null }) });
      dlg.close();
      toast(c.expired ? `${c.display_name} has access again.` : "Access updated.", "ok");
      loadHome();
    } catch (e) { $("#cs_err").innerHTML = errBox(e); }
  });
  $("#cs_remove").onclick = () => {
    const b = $("#cs_remove");
    if (!b.classList.contains("armed")) { b.classList.add("armed"); b.querySelector(".grow").textContent = `Tap again to remove ${c.display_name}`; return; }
    busy(b, "Removing", async () => {
      try {
        await api(P(`/caregivers/${encodeURIComponent(uid)}`), { method: "DELETE" });
        dlg.close(); toast("Caregiver removed.", "ok"); loadHome();
      } catch (e) { toast(e.message); }
    });
  };
  dlg.showModal();
  dlg.focus();
}
// A caregiver's own row: what they may do and until when, who can change it, and Leave (two taps).
const ROLE_WHAT = { editor: "Records notes and builds reports", viewer: "Reads the record only" };
const ownerName = () => CARERS.find((x) => x.role === "owner")?.display_name || "the owner";
function openMyAccess(c) {
  const dlg = $("#carersheet");
  const access = c.expired ? `Ended ${day(c.valid_until)}` : c.valid_until ? `Until ${day(c.valid_until)}` : "No end date";
  const me = isMe(c);
  dlg.innerHTML = `<div class="shead"><h2 id="cs_title">${me ? "Your access" : `${esc(c.display_name)}'s access`}</h2><button class="iconbtn" data-close aria-label="Close">${icon("x")}</button></div>
    <div class="cs_who">${avatar(c.display_name)}<div><div class="name">${esc(c.display_name)}${me ? ' <span class="muted">(you)</span>' : ""}</div>
      <div class="tiny muted">${esc(c.relation && c.relation !== c.role ? c.relation : PET.name)}</div></div></div>
    <div class="facts">
      <div><span class="muted">Role</span><b>${esc(humanize(c.role))}</b><span class="small muted">${esc(ROLE_WHAT[c.role] || "")}</span></div>
      <div><span class="muted">Access</span><b ${c.expired ? 'style="color:var(--bad)"' : ""}>${esc(access)}</b></div>
    </div>
    ${c.protected
      ? `<p class="small muted">${esc(PET.name)} is a shared demo pet that every visitor uses, so its care team stays as set up: this access cannot be changed or removed here.</p>`
      : `<p class="small muted">Only ${esc(ownerName())} (owner) can change your role or how long your access lasts.</p>
    <button type="button" id="cs_leave" class="rowbtn white danger">${icon("trash")}<span class="grow">Leave ${esc(PET.name)}</span></button>`}`;
  if ($("#cs_leave")) $("#cs_leave").onclick = () => {
    const b = $("#cs_leave");
    if (!b.classList.contains("armed")) { b.classList.add("armed"); b.querySelector(".grow").textContent = `Tap again to stop caring for ${PET.name}`; return; }
    busy(b, "Leaving", async () => {
      try {
        await api(P(`/caregivers/${encodeURIComponent(c.user_id)}`), { method: "DELETE" });
        dlg.close(); $("#accesssheet").close();
        toast("You left.", "ok");
        loadHome();
      } catch (e) { toast(e.message); }
    });
  };
  dlg.showModal();
  dlg.focus();
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-carer]"); if (b) openCarer(b.dataset.carer); });

function renderCarers() {
  $("#carers").innerHTML = CARERS.map((c) => carerRow(c)).join("")
    || `<div class="empty">No caregivers yet.</div>`;
  $("#teamwrap").classList.remove("hidden");
}

// Manage Access sheet
$("#accessbtn").onclick = () => { renderAccess(); $("#accesssheet").showModal(); $("#accesssheet").focus(); };
function renderAccess() {
  const owner = PET.role === "owner";
  const rows = CARERS.map((c) => carerRow(c, { avCls: "sm", manage: true })).join("");
  $("#accesssheet").innerHTML = `<div class="shead"><button class="iconbtn" data-close aria-label="Back">${icon("chevL")}</button><h2>Manage Access — ${esc(PET.name)}</h2></div>
    <div>${rows}</div>
    ${owner ? `<div class="row" style="margin-top:10px">
        <button id="invtoggle" class="sm">${icon("userplus")}Invite caregiver</button></div>
      <div id="invform" class="card hidden">
        <label class="field" for="invrole">Role</label>
        <select id="invrole"><option value="editor">Editor - can record</option><option value="viewer">Viewer - read only</option></select>
        <label class="field" for="invrel">Relation (optional)</label><input id="invrel" placeholder="partner, pet sitter...">
        <label class="field" for="invuntil">Access ends (optional)</label><input type="date" id="invuntil">
        <div class="row" style="margin-top:10px"><button id="invbtn">Create invite code</button></div>
        <div id="invout"></div><div id="invlist"></div>
      </div>` : `<p class="small muted access-note">Only ${esc(ownerName())} (owner) can invite caregivers and change access.</p>`}
    <div class="legend"><b>Owner:</b> manage access · <b>Editor:</b> record and update · <b>Viewer:</b> read only</div>`;
  if (owner) {
    $("#invtoggle").onclick = () => { $("#invform").classList.toggle("hidden"); if (!$("#invform").classList.contains("hidden")) loadInvites(); };
    $("#invbtn").onclick = () => busy($("#invbtn"), "Creating", async () => {
      const until = $("#invuntil").value;
      try {
        const r = await api(P("/invites"), { method: "POST", body: JSON.stringify({
          role: $("#invrole").value, relation: $("#invrel").value.trim() || null,
          access_until: until ? new Date(until + "T23:59:59").toISOString() : null }) });
        $("#invout").innerHTML = `<p class="small">Give this code to the ${esc(r.relation || r.role)}. It works once, until ${fmt(r.expires_at)}:</p><div class="code">${esc(r.code)}</div>`;
        loadInvites();
      } catch (e) { $("#invout").innerHTML = errBox(e); }
    });
  }
}
async function loadInvites() {
  try {
    const inv = await api(P("/invites"));
    $("#invlist").innerHTML = !inv.length ? `<div class="small muted" style="margin-top:10px">No open invite codes.</div>` : `<div class="small muted" style="margin-top:10px">Open codes</div>` + inv.map((i) => `<div class="li small"><span class="grow">${esc(humanize(i.role))}${i.relation ? " - " + esc(i.relation) : ""}, expires ${fmt(i.expires_at)}</span><button class="ghost sm" data-revoke="${esc(i.invite_id)}">Cancel</button></div>`).join("");
    $$("[data-revoke]").forEach((b) => b.onclick = () => busy(b, "Cancelling", async () => {
      try { await api(P(`/invites/${b.dataset.revoke}`), { method: "DELETE" }); } catch (e) { toast(e.message); }
      loadInvites();
    }));
  } catch (e) { $("#invlist").innerHTML = errBox(e); }
}

// settings: join a pet, add a pet
$("#joinbtn").onclick = () => busy($("#joinbtn"), "Joining", async () => {
  const code = $("#joincode").value.trim(); if (!code) return;
  try {
    const r = await api("/api/invites/accept", { method: "POST", body: JSON.stringify({ code }) });
    $("#joincode").value = ""; $("#joinsheet").dataset.back = ""; $("#joinsheet").close();
    remember(PET_KEY, r.pet_id);
    toast(`You now care for ${r.name} as ${r.role}.`, "ok");
    loadHome();
  } catch (e) { toast(e.message); }
});
onEnter($("#joincode"), "#joinbtn");
// ---------- add a pet / edit its details (one form, #petformsheet) ----------
// A searchable list for a text input (lib.js searchOptions): type to filter, arrows and Enter or a tap to choose.
// `custom` offers what was typed when nothing in the list matches it.
function comboBox(input, list, { options, chosen = () => [], onPick, custom = true }) {
  let items = [], active = -1;
  const close = () => { list.classList.add("hidden"); input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); };
  const paint = () => {
    list.innerHTML = items.map((it, i) => `<li role="option" id="${list.id}_${i}" data-i="${i}" aria-selected="${i === active}"
        class="${i === active ? "on" : ""}${it.custom ? " custom" : ""}">${it.custom ? `Add “${esc(it.custom)}”`
        : `${esc(it.o.name)}${it.aka ? ` <span class="aka">${esc(it.aka)}</span>` : ""}`}</li>`).join("");
    if (active >= 0) { input.setAttribute("aria-activedescendant", `${list.id}_${active}`); list.children[active]?.scrollIntoView({ block: "nearest" }); }
    else input.removeAttribute("aria-activedescendant");
  };
  const open = () => {
    const q = input.value.trim(), fq = q.toLowerCase();
    items = searchOptions(options, q, chosen()).map((o) => ({ o, aka: fq && !o.name.toLowerCase().includes(fq) ? o.aka.find((a) => a.toLowerCase().includes(fq)) : "" }));
    if (custom && q && !matchOption(options, q) && !chosen().some((c) => c.toLowerCase() === fq)) items.push({ custom: q });
    active = q && items.length ? 0 : -1;
    paint();
    list.classList.toggle("hidden", !items.length);
    input.setAttribute("aria-expanded", String(!!items.length));
  };
  const pick = (it) => { onPick(it.custom ? { name: it.custom } : it.o); close(); };
  input.addEventListener("input", open);
  input.addEventListener("focus", open);
  input.addEventListener("blur", () => setTimeout(close, 120));
  input.addEventListener("keydown", (e) => {
    const shown = !list.classList.contains("hidden");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!shown) { open(); return; }
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length; paint();
    } else if (e.key === "Enter") {
      // Enter chooses, never submits the form
      e.preventDefault();
      if (shown && items[active]) pick(items[active]);
      else if (custom && input.value.trim()) onPick({ name: input.value.trim() });
    } else if (e.key === "Escape" && shown) { e.preventDefault(); e.stopPropagation(); close(); }
  });
  list.addEventListener("mousedown", (e) => e.preventDefault());           // keep the focus in the input
  list.addEventListener("click", (e) => { const li = e.target.closest("li[data-i]"); if (li) { pick(items[+li.dataset.i]); input.focus(); } });
  return { open, close };
}

// Diagnosed conditions: chips for the chosen ones (pack conditions by code, the rest by name)
let PF_CONDS = [], PF_CONDS_AT_OPEN = "";
function paintConditions() {
  $("#pf_condchips").innerHTML = PF_CONDS.map((c, i) => `<li class="chipx"><span>${esc(c.name)}</span><button type="button"
      data-rmcond="${i}" aria-label="Remove ${esc(c.name)}">${icon("x")}</button></li>`).join("");
  $("#pf_condq").placeholder = PF_CONDS.length ? "Add another condition" : "Search, for example CKD";
}
function addCondition(item) {
  if (!addChoice(PF_CONDS, item)) toast(`${item.name} is already listed.`);
  $("#pf_condq").value = "";
  paintConditions();
}
const condCombo = comboBox($("#pf_condq"), $("#pf_condlist"), { options: CONDITION_CATALOG, chosen: () => PF_CONDS.map((c) => c.name), onPick: addCondition });
$("#pf_condchips").addEventListener("click", (e) => {
  const b = e.target.closest("[data-rmcond]"); if (!b) return;
  PF_CONDS.splice(+b.dataset.rmcond, 1); paintConditions(); $("#pf_condq").focus();
});
$("#pf_condq").addEventListener("keydown", (e) => {
  // Backspace in the empty search removes the last chip, as in other chip inputs
  if (e.key === "Backspace" && !e.target.value && PF_CONDS.length) { PF_CONDS.pop(); paintConditions(); condCombo.close(); }
});
$("#pf_condbox").addEventListener("click", (e) => { if (e.target === e.currentTarget || e.target.id === "pf_condchips") $("#pf_condq").focus(); });

// breed: one value, suggestions while typing; a breed the list does not have is kept as typed
comboBox($("#pf_breed"), $("#pf_breedlist"), { options: BREED_CATALOG, custom: false, onPick: (o) => { $("#pf_breed").value = o.name; } });

// sex and reproductive status: two controls, one stored text (lib.js formatSex); the second's label follows the first
let PF_SEX_TOUCHED = false;
const paintFixedLabel = () => { $("#pf_fixedlabel").textContent = fixedLabel($("#pf_sex").value); };
for (const id of ["#pf_sex", "#pf_fixed"]) $(id).addEventListener("change", () => { PF_SEX_TOUCHED = true; paintFixedLabel(); });

let editing = null;            // the pet being edited, or null when adding
function openPetForm(pet = null, back = "") {
  editing = pet;
  $("#petformsheet").dataset.back = back;
  $("#pf_title").textContent = pet ? `Edit ${pet.name}` : "Add a pet";
  $("#pf_save").textContent = pet ? "Save" : "Add pet";
  $("#pf_photowrap").classList.toggle("hidden", !!pet);          // an existing pet's photo is changed on Home
  $("#pf_name").value = pet?.name || "";
  $("#pf_breed").value = pet?.breed || "";
  $("#pf_born").value = pet?.birth_date || "";
  $("#pf_plan").value = (pet?.care_plan || []).join("\n");
  $("#pf_photo").value = "";
  const sx = parseSex(pet?.sex);
  $("#pf_sex").value = sx.sex; $("#pf_fixed").value = sx.fixed;
  PF_SEX_TOUCHED = false; paintFixedLabel();
  PF_CONDS = conditionChoices(pet?.conditions);
  PF_CONDS_AT_OPEN = JSON.stringify(conditionPayload(PF_CONDS));
  $("#pf_condq").value = "";
  paintConditions();
  $("#petformsheet").showModal();
  if (pet) $("#petformsheet").focus(); else $("#pf_name").focus();
}
$("#petform").onsubmit = (e) => { e.preventDefault(); $("#pf_save").click(); };
$("#pf_save").onclick = (e) => { e.preventDefault(); busy($("#pf_save"), editing ? "Saving" : "Adding", async () => {
  const name = $("#pf_name").value.trim(); if (!name) { toast("Give the pet a name."); $("#pf_name").focus(); return; }
  // a condition typed but not yet added is added, not dropped
  if ($("#pf_condq").value.trim()) addCondition({ name: $("#pf_condq").value.trim() });
  const typedBreed = $("#pf_breed").value.trim();
  const breed = typedBreed === (editing?.breed || "") ? typedBreed : matchOption(BREED_CATALOG, typedBreed)?.name || typedBreed;
  // an untouched sex is saved exactly as it was, so a value the two controls cannot show is never rewritten
  const sex = editing && !PF_SEX_TOUCHED ? editing.sex || null : formatSex($("#pf_sex").value, $("#pf_fixed").value);
  const body = { name, breed: breed || null, sex, birth_date: $("#pf_born").value || null,
    care_plan: $("#pf_plan").value.split("\n").map((x) => x.trim()).filter(Boolean) };
  const conds = conditionPayload(PF_CONDS);
  try {
    if (editing) {
      if (JSON.stringify(conds) !== PF_CONDS_AT_OPEN) body.condition_names = conds;
      await api(`/api/pets/${encodeURIComponent(editing.pet_id)}`, { method: "PATCH", body: JSON.stringify(body) });
      $("#petformsheet").close();
      toast("Details saved.", "ok");
      loadHome();
      return;
    }
    body.condition_names = conds;
    const r = await api("/api/pets", { method: "POST", body: JSON.stringify(body) });
    const photo = $("#pf_photo").files[0];
    if (photo) { try { await uploadPetPhoto(photo, r.pet_id); } catch (err) { toast(`${r.name} was added, but the photo was not: ${err.message}`); } }
    $("#petformsheet").dataset.back = "";
    $("#petformsheet").close();
    remember(PET_KEY, r.pet_id);
    toast(`${r.name} added.`, "ok");
    openTab("home");
  } catch (err) { toast(err.message); }
}); };

// ---------- evidence: the caregiver message behind a citation (a "Source" chip) ----------
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-mid]");
  if (a) { e.preventDefault(); showEvidence(a.dataset.mid, a.dataset.rel); }
});
const evidence = $("#evidence");
let evAudio = null;
evidence.addEventListener("close", () => { evAudio?.pause(); evAudio = null; });
async function showEvidence(mid, relation) {
  let m, err = null;
  try { m = await api(P(`/messages/${encodeURIComponent(mid)}`)); } catch (e) { m = null; if (e.status !== 404) err = e; }
  evidence.innerHTML = `<div class="shead"><h2>Source</h2><button class="iconbtn" data-close aria-label="Close">${icon("x")}</button></div>` + (!m
    ? (err ? errBox(err) : `<div class="empty">This note (${esc(mid)}) is no longer in the record.</div>`)
    : `<div class="li">${avatar(m.author)}<div class="grow"><div class="name">${esc(m.author)}${m.relation ? ` <span class="muted small">${esc(m.relation)}</span>` : ""}</div>
        <div class="tiny muted">${fmt(m.submitted_at)} · ${m.modality === "audio" ? "voice note" : "typed note"}${relation ? " · " + esc(relation) : ""} · ${esc(m.message_id)}</div></div></div>
      ${m.reply_to ? `<div class="small muted">answering ${esc(m.reply_to)}: "${esc(m.reply_to_transcript)}"</div>` : ""}
      <blockquote>${esc(m.transcript)}</blockquote>
      ${thumbs(m.photos, "big")}
      ${m.has_audio ? `<button id="evplay" class="ghost">${icon("play")}Play voice note</button>` : ""}`);
  if (m?.has_audio) $("#evplay").onclick = () => {
    evAudio?.pause();
    evAudio = new Audio(P(`/messages/${encodeURIComponent(mid)}/audio`));
    evAudio.play().catch(() => toast("Could not play this voice note."));
  };
  if (!evidence.open) evidence.showModal();
}

// ---------- 02 record & confirm ----------
let rec, chunks = [], replyTo = null, voiceOn = true, recT0 = 0, recTimer = null;
const mic = $("#mic");

// a reply (answering the agent's question, or correcting a pending entry) goes with the next note
function setReply(mid, label) {
  replyTo = mid;
  $("#replyhint").classList.toggle("hidden", !mid);
  if (!mid) return;
  $("#replyhint").innerHTML = `${icon("chat")}<span class="grow">${esc(label)}</span><button class="iconbtn" id="replycancel" aria-label="Cancel reply">${icon("x")}</button>`;
  $("#replycancel").onclick = () => setReply(null);
}

// STT_BACKEND=none is the default in .env.example, so a fresh deployment has no speech backend.
// Showing a dead microphone makes that look broken; say it instead.
function setVoiceAvailable(on) {
  voiceOn = on;
  mic.disabled = !on || !can("editor");
  mic.title = on ? "Hold to record" : "Voice notes are off in this deployment";
  if (!rec || rec.state !== "recording") $("#micstate").textContent = on ? "Hold to record" : "Voice notes are off here - type your note below";
}
function recUi(on) {
  mic.classList.toggle("rec", on); $("#halo").classList.toggle("rec", on);
  $("#mictimer").classList.toggle("hidden", !on);
  clearInterval(recTimer);
  if (on) {
    recT0 = Date.now(); $("#mictimer").textContent = "0:00";
    recTimer = setInterval(() => { const s = Math.floor((Date.now() - recT0) / 1000); $("#mictimer").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }, 250);
  }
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
      if (staged.length) fd.append("photo_ids", staged.map((x) => x.image_id).join(","));
      $("#micstate").innerHTML = `<span class="spin"></span>Transcribing...`;
      try { const r = await api(P("/observations/audio"), { method: "POST", body: fd, timeout: 60000 }); clearStaged(); showAgent(r); }
      catch (e) { $("#micstate").textContent = "Hold to record"; $("#agentout").innerHTML = errBox(e); }
    };
    rec.start(); recUi(true); $("#micstate").textContent = "Recording... release to send";
  } catch {
    recUi(false);
    $("#micstate").textContent = "Hold to record";
    toast(window.isSecureContext === false
      ? "Recording needs https or localhost. Type the note instead."
      : "No microphone access. Allow it in your browser, or type the note instead.");
  }
}
function stopRec() { if (rec?.state === "recording") { rec.stop(); recUi(false); } }
// press and hold; releasing anywhere stops the recording (releasing off the button used to leave the mic open)
mic.addEventListener("pointerdown", (e) => { e.preventDefault(); startRec(); });
document.addEventListener("pointerup", stopRec);
document.addEventListener("pointercancel", stopRec);
mic.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startRec(); } });
mic.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stopRec(); });
mic.addEventListener("contextmenu", (e) => e.preventDefault());   // long-press on phones

$("#sendtext").onclick = () => busy($("#sendtext"), "", async () => {
  const text = $("#typed").value.trim(); if (!text || !can("editor")) return;
  $("#typed").value = "";
  try {
    const r = await api(P("/observations/text"), { method: "POST", timeout: 60000,
      body: JSON.stringify({ text, reply_to: replyTo, photo_ids: staged.map((x) => x.image_id) }) });
    clearStaged(); showAgent(r);
  } catch (e) { $("#typed").value = text; $("#agentout").innerHTML = errBox(e); }   // the photos stay staged too
});
onEnter($("#typed"), "#sendtext");

// photos: each one is uploaded as soon as it is picked (so a slow upload is visible), then sent with the next note.
// A photo needs a note: the note's words are what the agent records, the photo is evidence attached to it.
const MAX_PHOTOS = 4;
let staged = [];        // [{image_id}] or [{pending: true, key}] while uploading
function renderStaged() {
  $("#staged").classList.toggle("hidden", !staged.length);
  $("#staged").innerHTML = staged.map((x) => x.pending
    ? `<span class="thumb pending"><span class="spin"></span></span>`
    : `<span class="thumb"><img src="${photoUrl(x.image_id)}" alt="Photo to send"><button class="unstage" data-unstage="${esc(x.image_id)}" aria-label="Remove photo">${icon("x")}</button></span>`).join("")
    + (staged.length ? `<span class="tiny muted stagehint">Sent with your next note</span>` : "");
}
function clearStaged(discard = false) {
  // discard: the photos were never sent (switched pet); remove them from the server too, best effort
  if (discard) staged.filter((x) => x.image_id).forEach((x) => api(P(`/photos/${encodeURIComponent(x.image_id)}`), { method: "DELETE" }).catch(() => {}));
  staged = []; renderStaged();
}
$("#addphoto").onclick = () => {
  if (!can("editor")) return;
  if (staged.length >= MAX_PHOTOS) { toast(`Up to ${MAX_PHOTOS} photos per note.`); return; }
  $("#photoin").click();
};
$("#photoin").onchange = async () => {
  const files = [...$("#photoin").files].slice(0, MAX_PHOTOS - staged.length);
  $("#photoin").value = "";
  await Promise.all(files.map(async (f) => {
    const slot = { pending: true };
    staged.push(slot); renderStaged();
    const fd = new FormData(); fd.append("file", f, f.name);
    try { Object.assign(slot, await api(P("/photos"), { method: "POST", body: fd, timeout: 60000 }), { pending: false }); }
    catch (e) { staged = staged.filter((x) => x !== slot); toast(e.message); }
    renderStaged();
  }));
};
$("#staged").addEventListener("click", (e) => {
  const b = e.target.closest("[data-unstage]");
  if (!b) return;
  const id = b.dataset.unstage;
  staged = staged.filter((x) => x.image_id !== id); renderStaged();
  api(P(`/photos/${encodeURIComponent(id)}`), { method: "DELETE" }).catch(() => {});
});

const DECISION = { new: "Saved", duplicate: "Same episode", clarify: "Question", conflict: "Conflicts with a record",
                   update: "Updated", needs_confirmation: "Awaiting confirmation", discarded: "Discarded" };
const decisionTag = (d) => `<span class="tag">${esc(DECISION[d] || humanize(d))}</span>`;
const candTitle = (c) => c ? `${humanize(c.event_type)}${c.time_text ? " · " + humanize(c.time_text) : c.occurred_start ? " · " + day(c.occurred_start) : ""}` : "";

function showAgent(r) {
  setReply(null); $("#micstate").textContent = voiceOn ? "Hold to record" : "Voice notes are off here - type your note below";
  let body = "";
  if (r.status === "query") body += `<div>${answerHtml(r.answer.text)}</div>`;
  if (r.status === "wrong_pet") {
    // held, not processed: the caregiver picks the pet it is about
    body += `<div class="name">${esc(r.question)}</div><div class="row" style="margin-top:8px">${r.options.map((o, i) =>
      `<button class="${i ? "" : "ghost"} sm" data-route="${esc(o.choice)}">${esc(o.label)}</button>`).join("")}</div>`;
  }
  let clarify = null;
  for (const it of r.items || []) {
    body += `<div style="margin:4px 0">${decisionTag(it.decision)} `;
    if (it.decision === "clarify") { body += `<b>${esc(it.question)}</b><div class="small muted">Answer by recording or typing now.</div>`; clarify = it.question; }
    else if (it.question) body += esc(it.question);
    // the category and date only: the extracted attributes stay in the record, not in this feedback
    else if (it.candidate) body += esc(candTitle(it.candidate));
    else if (it.event_id) body += `<span class="small muted">saved to ${esc(it.event_id)}</span>`;
    body += "</div>";
  }
  if (nothingRecorded(r)) {
    body += `<div id="norecord"><b>Nothing was saved.</b> I couldn't find a symptom, meal, drink, medicine or other care event in this note.
      <div class="small muted">Say what happened, for example how much she ate or how many times she vomited.</div></div>`;
  }
  $("#agentout").innerHTML = `<div class="small muted" style="text-align:right;margin-top:12px">You said</div>
    <div class="msg me"><div class="bubble me">${esc(r.transcript)}${thumbs(r.photos, "inbubble")}</div>${avatar(ME.user.display_name, "sm")}</div>
    ${body ? `<div class="card agent">${pawAvatar("sm")}<div class="grow">${body}</div></div>` : ""}`;
  if (clarify) setReply(r.message_id, `Answering: ${clarify}`);
  if (r.status === "wrong_pet") bindRoute(r);
  loadPending();
}
function bindRoute(r) {
  $$("[data-route]").forEach((b) => b.onclick = () => busy(b, "Saving", async () => {
    const move = b.dataset.route === "other_pet";
    try {
      const res = await api(P(`/messages/${encodeURIComponent(r.message_id)}/process`), {
        method: "POST", body: JSON.stringify(move ? { to_pet_id: r.other_pet.pet_id } : {}), timeout: 60000 });
      if (move) {   // follow the note to the pet it is about
        PET = ME.pets.find((p) => p.pet_id === res.pet_id) || PET;
        remember(PET_KEY, PET.pet_id);
        $("#petsel").value = PET.pet_id; syncPetPick();
        applyRole();
      }
      showAgent(res);
    } catch (e) { toast(e.message); }
  }));
}

const OPTION_LABEL = { confirm: "Confirm", discard: "Discard", keep_existing: "Keep existing", use_new: "Use new", mark_uncertain: "Mark uncertain" };
async function loadPending() {
  if ($("#record").classList.contains("active")) {
    loadCalendar();
    if ($("#savedsheet").open) refreshTimeline();
  }
  try {
    if (!PET) { $("#pending").innerHTML = `<div class="card empty">Nothing is waiting for confirmation.</div>`; return; }
    if (!$("#pending").children.length) $("#pending").innerHTML = `<div class="empty"><span class="spin"></span>Loading...</div>`;
    const ps = await api(P("/pending"));
    // Show photo evidence first, then put actionable items first within each group.
    ps.sort((a, b) => Number(Boolean(b.photos?.length)) - Number(Boolean(a.photos?.length)) || b.can_resolve - a.can_resolve);
    const edit = can("editor");
    $("#pending").innerHTML = ps.map((p) => {
      const title = humanize(p.candidate?.event_type) || humanize(p.kind);
      const opts = (p.options || []).slice().sort((a, b) => (b === "confirm") - (a === "confirm"));
      const actions = p.can_resolve ? opts.map((o) => `<button class="${o === "confirm" ? "" : "ghost"}" data-pid="${p.pending_id}" data-choice="${esc(o)}">${esc(OPTION_LABEL[o] || humanize(o))}</button>`).join("") : "";
      // "Correct" = a follow-up note with reply_to: the agent merges it into this entry (pipeline.process_message)
      const fix = edit ? `<button class="ghost" data-fix="${esc(p.message_id)}" data-q="${esc(candTitle(p.candidate) || title)}">${p.kind === "clarify" ? "Answer" : "Correct"}</button>` : "";
      return `<div class="card pend">
        <div class="pend-heading">
          <div class="title">${esc(title)}</div>
          ${p.submitted_at ? `<div class="submitted small muted">Submitted <time datetime="${esc(p.submitted_at)}">${esc(fmt(p.submitted_at))}</time></div>` : ""}
        </div>
        <div class="quote"><b>${esc(p.author)}</b>: "${esc(p.transcript)}"</div>
        ${thumbs(p.photos)}
        ${p.question ? `<div>${esc(p.question)}</div>` : ""}
        ${p.can_resolve || fix ? `<div class="actions">${actions}${fix}</div>` : ""}
        ${p.can_resolve ? "" : `<div class="small muted" style="margin-top:6px">Waiting for ${esc(p.assignee_names?.join(" or ") || (p.author_id === ME.user.user_id ? "the owner" : p.author))}.</div>`}
      </div>`;
    }).join("") || `<div class="card empty">Nothing waiting. New notes that need a decision show up here.</div>`;
    $$("[data-pid]").forEach((b) => b.onclick = () => busy(b, "Saving", async () => {
      try {
        const res = await api(P(`/pending/${b.dataset.pid}`), { method: "POST", body: JSON.stringify({ choice: b.dataset.choice }) });
        if (res.redecided_from) toast("Someone else logged this in the meantime - your note was added to their entry.");
        else toast(b.dataset.choice === "confirm" ? "Confirmed." : "Saved.", "ok");
      } catch (e) { toast(e.message); }
      loadPending();
    }));
    $$("[data-fix]").forEach((b) => b.onclick = () => {
      setReply(b.dataset.fix, `Correcting: ${b.dataset.q}. Record or type what should change.`);
      $("#typed").focus();
      $("#recorder").scrollIntoView({ block: "center", behavior: "smooth" });
    });
  } catch (e) {
    $("#pending").innerHTML = errBox(e, "retrypend");
    $("#retrypend").onclick = loadPending;
  }
}

// Both views show the same saved record, including links to its original notes and photos.
function savedRecord(e) {
  const canManage = e.event_id && can("editor");
  let actions = "";
  if (canManage) {
    actions = kebab(`<button type="button" data-edit-record="${esc(e.event_id)}" data-event-type="${esc(e.event_type)}">Edit record</button>
      <button type="button" class="danger" data-delete-record="${esc(e.event_id)}" data-version="${esc(e.current_version)}">Delete record</button>`);
  }
  return `<div class="ev">
    <div class="ev-heading"><b>${esc(humanize(e.event_type))}</b>${actions}</div>
    ${thumbs(e.photos)}
    <div class="chips" style="margin-top:6px">${e.evidence.map((x) => { const rel = evidenceLabel(x.relation);
      return `<a class="chip cite" href="#" data-mid="${esc(x.message_id)}" data-rel="${esc(x.relation)}">${icon("doc")}${esc(x.author)}${rel ? `<span class="rel">· ${esc(rel)}</span>` : ""}</a>`; }).join("")}</div></div>`;
}

let recordEdit = null;
const recordPath = (petId, id) => `/api/pets/${encodeURIComponent(petId)}/events/${encodeURIComponent(id)}`;
async function openRecordEdit(id, type) {
  const record = { petId: PET.pet_id, id };
  recordEdit = record;
  const dialog = $("#recordedit"), input = $("#recordedit_text"), save = $("#recordedit_save");
  $("#recordedit_title").textContent = `Edit ${humanize(type).toLowerCase()} record`;
  input.value = "";
  input.disabled = save.disabled = true;
  input.placeholder = "Loading…";
  dialog.showModal();
  try {
    const note = await api(`${recordPath(record.petId, id)}/note`);
    if (recordEdit !== record || !dialog.open) return;
    record.version = note.version;
    input.value = note.transcript;
    input.placeholder = "";
    input.disabled = save.disabled = false;
  } catch (e) {
    if (recordEdit === record && dialog.open) { dialog.close(); toast(e.message); }
  }
}
$("#recordedit_form").onsubmit = (e) => {
  e.preventDefault();
  const record = recordEdit;
  if (!record?.version || record.petId !== PET?.pet_id) return;
  busy($("#recordedit_save"), "Saving", async () => {
    const transcript = $("#recordedit_text").value.trim();
    if (!transcript) { toast("Enter the text of the note."); return; }
    try {
      await api(`${recordPath(record.petId, record.id)}/note`, {
        method: "PATCH", body: JSON.stringify({ version: record.version, transcript }), timeout: 60000,
      });
      if (recordEdit === record) $("#recordedit").close();
      toast("Record updated.", "ok");
      if (record.petId === PET?.pet_id && $("#record").classList.contains("active")) loadPending();
    } catch (e) {
      toast(e.message);
      if ([404, 409].includes(e.status) && record.petId === PET?.pet_id) loadPending();
    }
  });
};
document.addEventListener("click", async (e) => {
  const edit = e.target.closest("[data-edit-record]");
  const remove = e.target.closest("[data-delete-record]");
  if ((!edit && !remove) || !can("editor")) return;
  if (edit) { openRecordEdit(edit.dataset.editRecord, edit.dataset.eventType); return; }
  const petId = PET.pet_id;
  if (!await askConfirm("Delete saved record?", "This removes the record from the saved list and calendar.", "Delete", true)) return;
  try {
    await api(`${recordPath(petId, remove.dataset.deleteRecord)}?version=${encodeURIComponent(remove.dataset.version)}`, { method: "DELETE" });
    toast("Record deleted.", "ok");
  } catch (e) { toast(e.message); }
  if (petId === PET?.pet_id && $("#record").classList.contains("active")) loadPending();
});

// All saved records, newest first, grouped by day.
let tlOffset = 0, tlSeq = 0;
const TL_PAGE = 30;
$("#savedbtn").onclick = () => { $("#savedsheet").showModal(); refreshTimeline(); };
$("#moretl").onclick = () => busy($("#moretl"), "Loading", () => loadTimeline(true));
function refreshTimeline() {
  tlOffset = 0;
  ++tlSeq;
  $("#moretl").classList.add("hidden");
  $("#timeline").innerHTML = `<div class="empty"><span class="spin"></span>Loading...</div>`;
  loadTimeline();
}
async function loadTimeline(more = false) {
  const seq = tlSeq;
  const petId = PET?.pet_id;
  if (!PET) { $("#timeline").innerHTML = `<div class="empty">No pet yet.</div>`; return; }
  try {
    const tl = await api(P(`/timeline?limit=${TL_PAGE}&offset=${tlOffset}`));
    if (seq !== tlSeq || petId !== PET?.pet_id) return;
    tlOffset += tl.length;
    const html = [];
    let last = more ? $("#timeline").dataset.last : "";
    for (const e of tl) {
      const d = new Date(e.occurred_start).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
      if (d !== last) { html.push(`<div class="daygroup"><h4>${esc(d)}</h4></div>`); last = d; }
      html.push(savedRecord(e));
    }
    $("#timeline").dataset.last = last;
    if (more) $("#timeline").insertAdjacentHTML("beforeend", html.join(""));
    else $("#timeline").innerHTML = html.join("") || `<div class="empty">No confirmed records yet.</div>`;
    $("#moretl").classList.toggle("hidden", tl.length < TL_PAGE);
  } catch (e) {
    if (seq !== tlSeq || petId !== PET?.pet_id) return;
    if (more) { toast(e.message); return; }      // keep what is already listed
    $("#timeline").innerHTML = errBox(e, "retrytl");
    $("#retrytl").onclick = refreshTimeline;
  }
}

// Dates use the browser's local day boundaries, including days when the UTC offset changes.
const calendarDateLabel = new Intl.DateTimeFormat([], { dateStyle: "full" });
const calendarDayKey = (date) => [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"),
  String(date.getDate()).padStart(2, "0")].join("-");
const calendarMonthOf = (date) => new Date(date.getFullYear(), date.getMonth(), 1);
const calendarWeekdays = Array.from({ length: 7 }, (_, i) =>
  `<span class="calendar-weekday">${esc(new Date(2024, 0, 7 + i).toLocaleDateString([], { weekday: "short" }))}</span>`).join("");
let calendarPet = null, calendarMonth = null, calendarDay = null, calendarSeq = 0;
let calendarEvents = new Map();

function calendarDates() {
  const year = calendarMonth.getFullYear(), month = calendarMonth.getMonth();
  const first = 1 - calendarMonth.getDay();
  const days = new Date(year, month + 1, 0).getDate();
  const cells = Math.ceil((days - first + 1) / 7) * 7;
  return Array.from({ length: cells }, (_, i) => new Date(year, month, first + i));
}
function renderCalendar() {
  const days = calendarDates();
  const focusedDay = $("#caldays").contains(document.activeElement) ? document.activeElement.dataset.date : null;
  const monthName = calendarMonth.toLocaleDateString([], { month: "long" });
  $("#calyear").textContent = calendarMonth.getFullYear();
  $("#calmonth").textContent = monthName;
  $("#calyear").setAttribute("aria-label", `${calendarMonth.getFullYear()}, choose a year`);
  $("#calmonth").setAttribute("aria-label", `${monthName}, choose a month`);
  for (const b of ["#calprev", "#calnext", "#caltoday", "#calyear", "#calmonth"]) $(b).disabled = false;
  const now = calendarDayKey(new Date());
  $("#caldays").innerHTML = calendarWeekdays + days.map((date) => {
    const key = calendarDayKey(date), count = calendarEvents.get(key)?.length || 0;
    const label = `${calendarDateLabel.format(date)}${count ? `, ${count} saved ${count === 1 ? "record" : "records"}` : ""}`;
    return `<button type="button" class="calendar-day${date.getMonth() === calendarMonth.getMonth() ? "" : " outside"}"
      data-date="${key}" aria-label="${esc(label)}" aria-pressed="${key === calendarDay}"${key === now ? ' aria-current="date"' : ""}>
      <span class="calendar-number">${date.getDate()}</span>
      <span class="calendar-dots" aria-hidden="true">${"<span></span>".repeat(Math.min(count, 3))}</span>
    </button>`;
  }).join("");
  if (focusedDay) $(`#caldays [data-date="${focusedDay}"]`)?.focus({ preventScroll: true });
  const selected = days.find((date) => calendarDayKey(date) === calendarDay);
  const records = calendarEvents.get(calendarDay) || [];
  $("#calrecords").innerHTML = `<h3>${esc(calendarDateLabel.format(selected))}</h3>
    ${records.length ? records.map(savedRecord).join("") : '<div class="empty">No saved records for this date.</div>'}`;
}
async function loadCalendar() {
  const seq = ++calendarSeq;
  const petId = PET?.pet_id;
  if (calendarPet !== petId) {
    calendarPet = petId;
    calendarMonth = calendarDay = null;
    calendarEvents = new Map();
    $("#calyear").textContent = $("#calmonth").textContent = $("#caldays").innerHTML = "";
    closeCalPicker();
    for (const b of ["#calprev", "#calnext", "#caltoday", "#calyear", "#calmonth"]) $(b).disabled = true;
  }
  if (!petId) { $("#calrecords").innerHTML = '<div class="empty">No pet yet.</div>'; return; }
  const timelinePath = P("/timeline");
  $("#calrecords").innerHTML = '<div class="empty"><span class="spin"></span>Loading...</div>';
  try {
    if (!calendarMonth) {
      const [latest] = await api(`${timelinePath}?limit=1`);
      if (seq !== calendarSeq || petId !== PET?.pet_id) return;
      const date = latest ? new Date(latest.occurred_start) : new Date();
      calendarMonth = calendarMonthOf(date);
      calendarDay = calendarDayKey(date);
    }
    const days = calendarDates();
    const last = days[days.length - 1];
    const end = new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1);
    const params = new URLSearchParams({ start: days[0].toISOString(), end: end.toISOString(), limit: 100 });
    const events = new Map();
    let page, offset = 0;
    do {
      params.set("offset", offset);
      page = await api(`${timelinePath}?${params}`);
      if (seq !== calendarSeq || petId !== PET?.pet_id) return;
      for (const event of page) {
        const key = calendarDayKey(new Date(event.occurred_start));
        if (!events.has(key)) events.set(key, []);
        events.get(key).push(event);
      }
      offset += page.length;
    } while (page.length === 100);
    calendarEvents = events;
    renderCalendar();
  } catch (e) {
    if (seq !== calendarSeq || petId !== PET?.pet_id) return;
    $("#calrecords").innerHTML = errBox(e, "retrycalendar");
    $("#retrycalendar").onclick = loadCalendar;
  }
}
function selectCalendarDate(date) {
  if (calPick) closeCalPicker();
  const month = calendarMonthOf(date);
  calendarDay = calendarDayKey(date);
  if (month.getTime() !== calendarMonth.getTime()) {
    calendarMonth = month;
    renderCalendar();
    loadCalendar();
  } else {
    renderCalendar();
  }
}
// The year and the month open a picker in place of the dates: a year, then a month, goes straight there. Picking
// only redraws the picker; the month's records are fetched once, when a month is chosen.
let calPick = null, calPickYear = 0;
function closeCalPicker() {
  calPick = null;
  $("#calpicker").classList.add("hidden");
  $("#caldays").classList.remove("hidden");
  $("#calyear").setAttribute("aria-expanded", "false");
  $("#calmonth").setAttribute("aria-expanded", "false");
}
function openCalPicker(mode, year = calendarMonth.getFullYear()) {
  calPick = mode; calPickYear = year;
  const now = new Date(), shownY = calendarMonth.getFullYear(), shownM = calendarMonth.getMonth();
  const step = (attr, by, label) => `<button type="button" class="iconbtn" ${attr}="${by}" aria-label="${label}">${icon(by < 0 ? "chevL" : "chevR")}</button>`;
  let head, cells;
  if (mode === "year") {
    const first = yearPageStart(year);
    head = `${step("data-pickpage", -12, "Earlier years")}<span class="calpick-title">${first} – ${first + 11}</span>${step("data-pickpage", 12, "Later years")}`;
    cells = Array.from({ length: 12 }, (_, i) => first + i).map((y) => `<button type="button" data-pickyear="${y}"
      aria-pressed="${y === shownY}"${y === now.getFullYear() ? ' aria-current="date"' : ""}>${y}</button>`).join("");
  } else {
    head = `${step("data-pickstep", -1, "Previous year")}<button type="button" class="calpick-title" data-pickmode="year"
      aria-label="${year}, choose a year">${year}</button>${step("data-pickstep", 1, "Next year")}`;
    cells = Array.from({ length: 12 }, (_, m) => `<button type="button" data-pickmonth="${m}"
      aria-label="${esc(new Date(year, m, 1).toLocaleDateString([], { month: "long", year: "numeric" }))}"
      aria-pressed="${year === shownY && m === shownM}"${year === now.getFullYear() && m === now.getMonth() ? ' aria-current="date"' : ""}>
      ${esc(new Date(2024, m, 1).toLocaleDateString([], { month: "short" }))}</button>`).join("");
  }
  const picker = $("#calpicker");
  picker.innerHTML = `<div class="calpick-head">${head}</div><div class="calpick-grid">${cells}</div>`;
  picker.setAttribute("aria-label", mode === "year" ? "Choose a year" : `Choose a month in ${year}`);
  picker.classList.remove("hidden");
  $("#caldays").classList.add("hidden");
  $("#calyear").setAttribute("aria-expanded", String(mode === "year"));
  $("#calmonth").setAttribute("aria-expanded", String(mode === "month"));
}
$("#calyear").onclick = () => (calPick === "year" ? closeCalPicker() : openCalPicker("year"));
$("#calmonth").onclick = () => (calPick === "month" ? closeCalPicker() : openCalPicker("month"));
$("#calpicker").onclick = (e) => {
  const b = e.target.closest("button"); if (!b) return;
  const d = b.dataset;
  // the picker is redrawn, so the focus goes back to the matching button in the new one
  const refocus = (sel) => $(`#calpicker ${sel}`)?.focus();
  if (d.pickpage) { openCalPicker("year", calPickYear + Number(d.pickpage)); refocus(`[data-pickpage="${d.pickpage}"]`); }
  else if (d.pickstep) { openCalPicker("month", calPickYear + Number(d.pickstep)); refocus(`[data-pickstep="${d.pickstep}"]`); }
  else if (d.pickmode) { openCalPicker("year", calPickYear); refocus('[aria-pressed="true"], [data-pickyear]'); }
  else if (d.pickyear) { openCalPicker("month", Number(d.pickyear)); refocus('[aria-pressed="true"], [data-pickmonth]'); }
  else if (d.pickmonth) {
    const key = monthJump(calendarDay, calPickYear, Number(d.pickmonth));
    closeCalPicker();
    selectCalendarDate(new Date(`${key}T00:00:00`));
    $("#calmonth").focus();
  }
};
// Escape closes the picker, wherever the focus is in the calendar (the year or month button, or the picker)
$(".record-calendar").addEventListener("keydown", (e) => {
  if (e.key === "Escape" && calPick) { e.preventDefault(); e.stopPropagation(); const back = calPick === "year" ? "#calyear" : "#calmonth"; closeCalPicker(); $(back).focus(); }
});
$("#caltoday").onclick = () => { closeCalPicker(); selectCalendarDate(new Date()); };
$("#calprev").onclick = () => selectCalendarDate(new Date(calendarMonth.getFullYear(), calendarMonth.getMonth() - 1, 1));
$("#calnext").onclick = () => selectCalendarDate(new Date(calendarMonth.getFullYear(), calendarMonth.getMonth() + 1, 1));
$("#caldays").onclick = (e) => {
  const key = e.target.closest("[data-date]")?.dataset.date;
  if (!key) return;
  selectCalendarDate(new Date(`${key}T00:00:00`));
  $(`#caldays [data-date="${key}"]`)?.focus({ preventScroll: true });
};

// ---------- 03 visit report ----------
// A report can only cover days that have happened, and the range has to run forwards.
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const shortYmd = (s) => s ? new Date(s + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric" }) : "";
function showRangeError(msg) {
  $("#rerror").textContent = msg;
  $("#rerror").classList.toggle("hidden", !msg);
}
function clampDates(changed) {
  showRangeError("");
  const from = $("#rfrom"), to = $("#rto"), max = today();
  from.max = to.max = max;
  // whichever field the user just touched is the one they meant; move the other one
  ({ from: from.value, to: to.value } = clampRange({ from: from.value, to: to.value, max }, changed));
  from.max = to.value || max;          // the native picker greys out impossible days
  to.min = from.value || "";
  $("#rrange").textContent = from.value && to.value ? `${shortYmd(from.value)} – ${shortYmd(to.value)}` : "";
}
// default range: the last 30 days, ending today
{
  const end = today(), start = new Date(end + "T12:00:00");
  start.setDate(start.getDate() - 29);
  $("#rto").value = end;
  $("#rfrom").value = start.getFullYear() + "-" + String(start.getMonth() + 1).padStart(2, "0") + "-" + String(start.getDate()).padStart(2, "0");
}
$("#rfrom").onchange = () => clampDates("from");
$("#rto").onchange = () => clampDates("to");
clampDates();

// the report Markdown as HTML (Preview and the fallback when the sections cannot be read); `order` numbers the notes
const mdHtml = (md, order) => numberCites(esc(md)
  .replace(/^### (.*)$/gm, "<h3>$1</h3>").replace(/^## (.*)$/gm, "<h2>$1</h2>").replace(/^# (.*)$/gm, "<h1>$1</h1>")
  .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(?<!\w)_(.+?)_(?!\w)/g, "<i>$1</i>").replace(/^- (.*)$/gm, "&bull; $1")
  .replace(/\n/g, "<br>"), order);
// one chip per note behind a line, labelled with the note's number in this report (the PDF's Evidence number)
const sourceChips = (mids, order) => [...new Set(mids)].map((m) => [m, order.indexOf(m) + 1]).filter(([, n]) => n > 0)
  .sort((a, b) => a[1] - b[1])
  .map(([m, n]) => `<a class="chip cite" href="#" data-mid="${esc(m)}">${icon("doc")}Source [${n}]</a>`).join("");
const reportOrder = (r) => r.citations || citeOrder(r.markdown);

let REPORT = null;
const REPORT_HINT = $("#reportout").innerHTML;   // the "pick dates and generate" empty state from index.html
// The report tab: without a pet there is nothing to report on, so it says so and offers Add a pet / Join; with one,
// the saved reports are listed under the form (every caregiver can download them; owners and editors generate them)
async function loadReportTab() {
  if (!PET) {
    REPORT = null;
    $("#savedreports").classList.add("hidden");
    $("#reportout").innerHTML = isSharedDemo() ? '<div class="card empty">No demo cases are available.</div>'
      : `<div class="card empty nopet">${noPetHtml("Reports are built from a pet's saved records. Add a pet, or join one with the code its owner gave you, before generating a report.")}</div>`;
    return;
  }
  if ($("#reportout .nopet")) $("#reportout").innerHTML = REPORT_HINT;          // a pet was added since
  await loadSavedReports();
}
let reportsSeq = 0;
const generatedAt = new Intl.DateTimeFormat([], { dateStyle: "medium", timeStyle: "short" });
function reportRow(r) {
  const period = reportPeriodLabel(r.period_start, r.period_end) || `${r.period_start} – ${r.period_end}`;
  const made = r.created_at ? new Date(r.created_at) : null;
  return `<div class="li reportrow"><span class="gicon">${icon("doc")}</span>
    <div class="grow"><div class="name">${esc(period)}</div>
      ${made && !isNaN(made) ? `<div class="small muted">Generated ${esc(generatedAt.format(made))}</div>` : ""}</div>
    <a class="btn ghost sm dl" href="${P(`/reports/${encodeURIComponent(r.report_id)}.pdf`)}" download
      aria-label="Download PDF, ${esc(period)}">${icon("download")}<span>Download PDF</span></a></div>`;
}
async function loadSavedReports() {
  const pet = PET, seq = ++reportsSeq, list = $("#reportlist");
  $("#savedreports").classList.remove("hidden");
  if (list.dataset.pet !== pet.pet_id) list.innerHTML = '<div class="card empty"><span class="spin"></span>Loading saved reports...</div>';
  list.dataset.pet = pet.pet_id;
  try {
    const reports = await api(P("/reports"));
    if (seq !== reportsSeq || PET !== pet) return;
    list.innerHTML = reports.length ? `<div class="card list">${reports.map(reportRow).join("")}</div>`
      : `<div class="card empty">No saved reports for ${esc(pet.name)} yet. ${can("editor")
        ? "Generate one above and it will be listed here." : "Reports that an owner or editor generates will be listed here."}</div>`;
  } catch (e) {
    if (seq === reportsSeq && PET === pet) list.innerHTML = errBox(e);
  }
}

$("#mkreport").onclick = () => busy($("#mkreport"), "Building", async () => {
  if (!PET) { loadReportTab(); return; }
  if (!can("editor")) return;
  // checked here as well as by the API: a range that cannot be built is never sent
  const problem = reportRangeError({ from: $("#rfrom").value, to: $("#rto").value, max: today() });
  showRangeError(problem);
  if (problem) { $(problem.startsWith("The end") ? "#rto" : "#rfrom").focus(); return; }
  $("#reportout").innerHTML = `<div class="card empty"><span class="spin"></span>Building the report...</div>`;
  try {
    const r = await api(P("/reports"), { method: "POST", body: JSON.stringify({ start: $("#rfrom").value, end: $("#rto").value }), timeout: 60000 });
    REPORT = r;
    const rep = parseReport(r.markdown);
    const order = reportOrder(r);
    const notesShown = (it) => it.notes.filter((n) => !isPhotoNote(n));   // the thumbnails say it
    const pdf = P(`/reports/${r.report_id}.pdf`);
    const obs = rep.groups.map((g) => `<div class="rgroup">${esc(g.section)}${g.count ? ` (${g.count})` : ""}</div>` + g.items.map((it) => `
        <div class="robs"><div class="when" title="${esc(it.when)}">${esc(whenLabel(it.when) || it.when)}</div>
          <div class="what">${esc(it.text)}</div>
          ${notesShown(it).length ? `<div class="tiny muted">${notesShown(it).map(esc).join(" · ")}</div>` : ""}
          ${thumbs(photosFor(it.mids, r.photos))}
          <div class="chips">${sourceChips(it.mids, order)}</div></div>`).join("")).join("");
    const unc = rep.uncertainties.map((u) => `<div class="ut">${esc(u.title)}</div><div class="ud">${esc(u.text)}</div>
        ${u.mids.length ? `<div class="chips" style="margin-top:6px">${sourceChips(u.mids, order)}</div>` : ""}`).join("");
    $("#reportout").innerHTML = rep.groups.length || rep.summary ? `
      ${rep.summary ? `<div class="card"><div class="rsect">${petAvatar(PET, "xs")}Summary</div><div class="small" style="margin-top:6px">${mdHtml(rep.summary, order)}</div></div>` : ""}
      <div class="card"><div class="rsect"><span class="ic">${icon("check")}</span>Confirmed observations</div>
        ${obs || `<div class="empty">No confirmed observations in this period.</div>`}</div>
      <div class="card unc"><div class="rsect"><span class="ic">${icon("help")}</span>Uncertainty</div>
        ${unc || `<div class="ud" style="margin-top:8px">None recorded.</div>`}</div>
      ${rep.footer ? `<p class="foot">${esc(rep.footer)}</p>` : ""}`
      : `<div class="card md">${mdHtml(r.markdown, order)}</div>`;
    $("#reportout").insertAdjacentHTML("beforeend", `<a class="btn big block" href="${pdf}" download>${icon("doc")}Export PDF</a>`);
    $("#rpreview").disabled = false; $("#rpreview").title = "";
    loadSavedReports();
  } catch (e) {
    $("#reportout").innerHTML = errBox(e, "retryrep");
    $("#retryrep").onclick = () => $("#mkreport").click();
  }
});
$("#rpreview").onclick = () => {
  if (!REPORT) return;
  $("#previewdlg").innerHTML = `<div class="shead row" style="justify-content:space-between"><b>Preview</b>
      <button class="iconbtn" data-close aria-label="Close preview">${icon("x")}</button></div>
    <div class="card md">${mdHtml(REPORT.markdown, reportOrder(REPORT))}</div>
    <a class="btn big block" href="${P(`/reports/${REPORT.report_id}.pdf`)}" download>${icon("doc")}Export PDF</a>`;
  $("#previewdlg").showModal();
};

// ---------- 04 ask ----------
const userBubble = (q) => `<div class="msg me"><div class="bubble me">${esc(q)}</div>${avatar(ME?.user.display_name || "You", "sm")}</div>`;
const botBubble = (inner, id = "") => `<div class="msg">${pawAvatar("sm")}<div class="bubble bot" ${id ? `id="${id}"` : ""}>${inner}</div></div>`;
const sourcesChip = (cs) => !cs?.length ? "" : `<details class="sources"><summary>${icon("doc")}Sources (${cs.length})</summary>
  ${cs.map((c) => `<div class="src">[${esc(c.n)}] <a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.title)}</a>${c.publisher ? ` - ${esc(c.publisher)}` : ""}</div>`).join("")}</details>`;
// Typed response: /api/ask returns the whole answer at once (no streaming), so it is revealed a few characters at a
// time. The final HTML goes in first and only its text nodes are emptied and refilled, so bold text and line breaks
// keep their structure while typing. At most ~2.5 s however long the answer; instant with reduced motion.
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
function typeOut(el, html) {
  el.innerHTML = html;
  if (reducedMotion()) return Promise.resolve();
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push({ node: walker.currentNode, text: walker.currentNode.nodeValue });
  const total = nodes.reduce((n, x) => n + x.text.length, 0);
  if (!total) return Promise.resolve();
  nodes.forEach((x) => { x.node.nodeValue = ""; });
  el.setAttribute("aria-busy", "true");            // screen readers read the answer once, when it is complete
  el.classList.add("typing-on");
  const perFrame = Math.max(1, Math.ceil(total / (2500 / 16)));
  let shown = 0;
  return new Promise((resolve) => {
    const step = () => {
      shown = Math.min(total, shown + perFrame);
      let left = shown;
      for (const x of nodes) {
        const n = Math.min(left, x.text.length);
        x.node.nodeValue = x.text.slice(0, n);
        left -= n;
      }
      if (shown < total) { requestAnimationFrame(step); return; }
      el.removeAttribute("aria-busy");
      el.classList.remove("typing-on");
      resolve();
    };
    requestAnimationFrame(step);
  });
}

// ---------- conversations ----------
// Every question belongs to a conversation (the server creates one with the first question). The open one is
// remembered so a refresh shows it again; one that no longer exists (deleted, or another demo user's) answers 404
// and the tab simply starts fresh.
const CONV_KEY = "betterpaws.conv";
const TURN_PAGE = 20, CONV_PAGE = 30;
let CONV = recall(CONV_KEY) || "";
let shownConv = null;          // the conversation #chat currently shows ("" = a new, empty one; null = not loaded)
let oldestTurn = null;         // turn_id of the first turn on screen, for "Show earlier questions"
let asking = false;            // a question is in flight: a tab revisit must not repaint #chat under it
let view = 0;                  // bumped whenever #chat is repainted; an answer arriving for an older view is dropped
const setConv = (id) => { CONV = id || ""; remember(CONV_KEY, CONV); };
const turnHtml = (t) => userBubble(t.question) + botBubble(answerHtml(t.answer) + sourcesChip(t.citations));
// Suggested questions only fill the question box: the caregiver reads, edits and sends it themselves.
// Each was checked against Gemini and the knowledge base: a specific answer with citations.
const ASK_SUGGESTIONS = ["How can I encourage my cat to drink more water?", "What are signs that my cat is in pain?",
  "What changes should I watch for in a senior cat?", "How can I help my cat with kidney disease eat well?"];
// the introduction is for tablets and desktops (style.css hides .wide-only on phones, where the sentence alone shows)
const askEmpty = () => `<div id="askempty" class="empty"><div class="askintro wide-only"><span class="aki">${icon("pawheart")}</span>
  <h2>What would you like to know?</h2><div class="asksug">${ASK_SUGGESTIONS.map((q) =>
    `<button type="button" class="sug" data-suggest="${esc(q)}">${esc(q)}</button>`).join("")}</div></div>Ask anything about caring for your cat. Your questions are saved here.</div>`;
$("#chat").addEventListener("click", (e) => {
  const b = e.target.closest("[data-suggest]");
  if (!b) return;
  $("#question").value = b.dataset.suggest;
  $("#question").focus();
});
const turnsUrl = (before) => `/api/conversations/${encodeURIComponent(CONV)}/turns?limit=${TURN_PAGE}${before ? `&before=${before}` : ""}`;

// force = the user picked a conversation (or a new one): always repaint, even with an answer still on its way
async function loadAsk(force = false) {
  if (!force && (asking || shownConv === CONV)) return;
  const want = CONV;
  shownConv = want;
  view += 1;
  oldestTurn = null;
  $("#earlier").classList.add("hidden");
  if (!want) { $("#chat").innerHTML = askEmpty(); return; }
  $("#chat").innerHTML = `<div class="empty"><span class="spin"></span>Loading...</div>`;
  try {
    const turns = await api(turnsUrl());
    if (CONV !== want) return;                     // switched conversation while this was loading
    $("#chat").innerHTML = turns.map(turnHtml).join("") || askEmpty();
    oldestTurn = turns[0]?.turn_id ?? null;
    $("#earlier").classList.toggle("hidden", turns.length < TURN_PAGE);
    $("#chat").lastElementChild?.scrollIntoView({ block: "end" });
  } catch (e) {
    if (CONV !== want) return;
    if (e.status === 404) { setConv(""); shownConv = ""; $("#chat").innerHTML = askEmpty(); return; }
    shownConv = null;
    $("#chat").innerHTML = errBox(e, "retryask");
    $("#retryask").onclick = () => loadAsk(true);
  }
}

// the header's divider shows only while content is scrolled beneath it (style.css: .tab > .hdr)
addEventListener("scroll", () => document.body.classList.toggle("scrolled", scrollY > 2), { passive: true });
$("#chatscroll").addEventListener("scroll", (e) => $("#ask").classList.toggle("scrolled", e.target.scrollTop > 2), { passive: true });

// older turns go on top; the chat is shifted by what was added so the turn being read stays put
$("#earlier").onclick = () => busy($("#earlier"), "Loading", async () => {
  try {
    const turns = await api(turnsUrl(oldestTurn));
    const box = $("#chatscroll"), h = box.scrollHeight;
    $("#chat").insertAdjacentHTML("afterbegin", turns.map(turnHtml).join(""));
    box.scrollTop += box.scrollHeight - h;
    if (turns.length) oldestTurn = turns[0].turn_id;
    $("#earlier").classList.toggle("hidden", turns.length < TURN_PAGE);
  } catch (e) { toast(e.message); }
});

function openConv(id) {
  $("#convsheet").close();
  setConv(id);
  loadAsk(true);
  if (!id) $("#question").focus();
}

let convBefore = null;
async function loadConvs(more = false) {
  if (!more) { convBefore = null; $("#convlist").innerHTML = `<div class="empty"><span class="spin"></span>Loading...</div>`; }
  try {
    const cs = await api(`/api/conversations?limit=${CONV_PAGE}${convBefore ? `&before=${encodeURIComponent(convBefore)}` : ""}`);
    const html = cs.map((c) => `<div class="conv ${c.conversation_id === CONV ? "on" : ""}">
      <button class="rowbtn white" data-open="${esc(c.conversation_id)}"><b>${esc(c.title)}</b>
        <span class="small muted">${esc(relTime(c.updated_at))} · ${c.turns} question${c.turns === 1 ? "" : "s"}</span></button>
      <button class="iconbtn" data-delconv="${esc(c.conversation_id)}" aria-label="Delete ${esc(c.title)}">${icon("trash")}</button></div>`).join("");
    if (more) $("#convlist").insertAdjacentHTML("beforeend", html);
    else $("#convlist").innerHTML = html || `<div class="empty">No conversations yet.</div>`;
    if (cs.length) convBefore = cs[cs.length - 1].updated_at;
    $("#moreconv").classList.toggle("hidden", cs.length < CONV_PAGE);
  } catch (e) {
    if (more) { toast(e.message); return; }
    $("#convlist").innerHTML = errBox(e, "retryconv");
    $("#retryconv").onclick = () => loadConvs();
  }
}
$("#convbtn").onclick = () => { $("#convsheet").showModal(); loadConvs(); };
$("#moreconv").onclick = () => busy($("#moreconv"), "Loading", () => loadConvs(true));
$("#newchat").onclick = () => openConv("");
$("#convlist").addEventListener("click", async (e) => {
  const open = e.target.closest("[data-open]");
  if (open) { openConv(open.dataset.open); return; }
  const del = e.target.closest("[data-delconv]");
  if (!del) return;
  if (!(await askConfirm("Delete this conversation?", "Its questions and answers are removed for good.", "Delete", true))) return;
  try {
    await api(`/api/conversations/${encodeURIComponent(del.dataset.delconv)}`, { method: "DELETE" });
    del.closest(".conv").remove();
    if (!$("#convlist .conv")) $("#convlist").innerHTML = `<div class="empty">No conversations yet.</div>`;
    if (del.dataset.delconv === CONV) { setConv(""); loadAsk(true); }
    toast("Conversation deleted.", "ok");
  } catch (err) { toast(err.message); }
});

$("#askbtn").onclick = () => busy($("#askbtn"), "", async () => {
  const q = $("#question").value.trim(); if (!q) return;
  $("#question").value = "";
  $("#askempty")?.remove();
  $("#chat").insertAdjacentHTML("beforeend", userBubble(q));
  // placeholder so the first question (reranker warm-up, ~3s) does not look frozen
  $("#chat").insertAdjacentHTML("beforeend", botBubble(`<span class="typing" aria-hidden="true"><span></span><span></span><span></span></span> Searching the care library...`, "thinking"));
  const bubble = $("#thinking");
  bubble.removeAttribute("id");
  bubble.scrollIntoView({ block: "nearest" });
  // If the user switches conversation before the answer is in, it is still saved (in the conversation it was asked
  // in) but must not be drawn into, or change, the one now on screen.
  const myView = view;
  asking = true;
  try {
    // the pet on screen when the question was sent: the answer may draw on its record (profile, care plan, notes)
    const pet = PET ? { id: PET.pet_id, name: PET.name } : null;
    const a = await api("/api/ask", { method: "POST", body: JSON.stringify({ question: q, conversation_id: CONV || null, pet_id: pet?.id || null }), timeout: 45000 });
    if (view !== myView) return;
    setConv(a.conversation_id);
    shownConv = CONV;
    await typeOut(bubble, answerHtml(a.answer));
    // says when the answer drew on the pet's record, so it is not read as general advice (or vice versa)
    if (a.personalized && pet) bubble.insertAdjacentHTML("beforeend", `<div class="recnote">${icon("doc")}Uses ${esc(pet.name)}'s record</div>`);
    bubble.insertAdjacentHTML("beforeend", sourcesChip(a.citations));   // the sources appear once the answer is complete
  } catch (e) {
    if (view !== myView) return;
    if (e.status === 404) { setConv(""); shownConv = ""; }   // the conversation was deleted elsewhere: the next question starts a new one
    bubble.innerHTML = errBox(e);
  } finally {
    asking = false;                // the send button is disabled while asking, so there is never a second one in flight
  }
  if (bubble.isConnected) bubble.scrollIntoView({ block: "nearest" });
});
onEnter($("#question"), "#askbtn");

// ---------- 05 support groups + newsletter ----------
// the segment is in the URL (?tab=newsletter) so a link can open it
function setUrlTab(v) {
  const u = new URL(location.href);
  if (v) u.searchParams.set("tab", v); else u.searchParams.delete("tab");
  history.replaceState(null, "", u);
}
function setSub(sub) {
  $$(".seg button").forEach((x) => { x.classList.toggle("on", x.dataset.sub === sub); x.setAttribute("aria-selected", x.dataset.sub === sub); });
  $("#grp").classList.toggle("hidden", sub !== "grp");
  $("#news").classList.toggle("hidden", sub !== "news");
  $("#groups").classList.toggle("newsmode", sub === "news");      // shows the ZIP search and the updated time
  $("#grptitle").textContent = sub === "news" ? "Pet Care News" : "Support Groups";
  setUrlTab(sub === "news" ? "newsletter" : null);
  if (sub === "news" && !$("#newslist").dataset.loaded) loadNews();
}
$$(".seg button").forEach((b) => b.onclick = () => setSub(b.dataset.sub));
function loadGroupsTab() { if ($("#news").classList.contains("hidden")) loadGroups(); }

let OPEN_GROUP = null;
const gRow = (g, right, cap) => `<div class="li"><span class="gicon">${icon("people")}</span>
  <div class="grow"><div class="name">${esc(g.name)}</div><div class="cap">${esc(cap)}</div></div>${right}</div>`;
async function loadGroups() {
  const empty = (t) => `<div class="empty">${t}</div>`;
  for (const k of ["#grec", "#gmine", "#glist"]) if (!$(k).children.length) $(k).innerHTML = `<div class="empty"><span class="spin"></span>Loading...</div>`;
  try {
    const [rec, all] = await Promise.all([api("/api/groups/recommended"), api(`/api/groups?search=${encodeURIComponent($("#gsearch").value)}`)]);
    const recIds = new Set(rec.map((g) => g.group_id));
    const mine = all.filter((g) => g.joined), rest = all.filter((g) => !g.joined && !recIds.has(g.group_id));
    $("#grec").innerHTML = rec.map((g) => gRow(g, `<button class="sm" data-join="${esc(g.group_id)}">Join</button>`, whyLabel(g.why))).join("") || empty("No new recommendations.");
    $("#gmine").innerHTML = mine.map((g) => gRow(g, `<button class="pill" data-open="${esc(g.group_id)}" style="min-height:36px;border:0">Joined</button>
        ${kebab(`<button data-open="${esc(g.group_id)}">Open chat</button><button class="danger" data-leave="${esc(g.group_id)}">Leave group</button>`)}`,
        `${g.members ?? ""} member${g.members === 1 ? "" : "s"}`)).join("") || empty("You have not joined a group yet.");
    $("#glist").innerHTML = rest.map((g) => gRow(g, `<button class="ghost sm" data-view="${esc(g.group_id)}">View</button>`, g.description)).join("")
      || empty($("#gsearch").value ? "No other groups match that search." : "No other groups.");
    GROUPS = Object.fromEntries([...rec, ...all].map((g) => [g.group_id, g]));
    $$("[data-join]").forEach((b) => b.onclick = () => busy(b, "Joining", async () => {
      try { await api(`/api/groups/${b.dataset.join}/join`, { method: "POST" }); toast("Joined.", "ok"); await loadGroups(); openChat(b.dataset.join, { reveal: true }); }
      catch (e) { toast(e.message); }
    }));
    $$("[data-leave]").forEach((b) => b.onclick = async () => {
      if (!(await askConfirm("Leave this group?", "You can join again any time.", "Leave", true))) return;
      try { await api(`/api/groups/${b.dataset.leave}/leave`, { method: "POST" }); toast("You left the group.", "ok"); if (OPEN_GROUP === b.dataset.leave) closeChat(); loadGroups(); }
      catch (e) { toast(e.message); }
    });
    $$("[data-open], [data-view]").forEach((b) => b.onclick = () => openChat(b.dataset.open || b.dataset.view, { reveal: true }));
    if (OPEN_GROUP && GROUPS[OPEN_GROUP]) openChat(OPEN_GROUP);
    else if (!OPEN_GROUP && mine.length) openChat(mine[0].group_id);
  } catch (e) {
    $("#grec").innerHTML = errBox(e, "retrygrp");
    $("#gmine").innerHTML = $("#glist").innerHTML = "";
    $("#retrygrp").onclick = loadGroups;
  }
}
let GROUPS = {}, searchT = null;
$("#gsearch").oninput = () => { clearTimeout(searchT); searchT = setTimeout(loadGroups, 250); };
function closeChat() { OPEN_GROUP = null; CHAT = null; $("#gchat").classList.add("hidden"); $("#gchat").dataset.gid = ""; }

// ---------- group discussion ----------
// Messages from the signed-in caregiver (matched by user id) sit on the right in green, others on the left with
// their name. Time separators replace per-message times (lib.js chatLayout). The header and composer stay put while
// the message list scrolls; a refresh keeps the reader's place unless they were already at the latest message.
let CHAT = null;                 // { gid, ms }: the open discussion, oldest message first
let CHAT_SENDING = false;
const NEAR_LATEST_PX = 80;
const chatAtLatest = (list) => list.scrollHeight - list.scrollTop - list.clientHeight < NEAR_LATEST_PX;
function chatToLatest(smooth = false) {
  const list = $("#gmsgs");
  if (!list) return;
  list.scrollTo({ top: list.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  $("#glatest").classList.add("hidden");
  $("#glatest").dataset.fresh = "";
}
function chatLatestButton() {
  const list = $("#gmsgs"), b = $("#glatest");
  if (!list || !b) return;
  const away = list.scrollHeight - list.scrollTop - list.clientHeight > 160;
  if (!away) b.dataset.fresh = "";
  b.classList.toggle("hidden", !away && !b.dataset.fresh);
  b.querySelector("span").textContent = b.dataset.fresh ? "New messages" : "Latest";
}
function chatMessageHtml(x) {
  const { m, mine, first, last } = x;
  const who = mine ? "You" : m.author || "A member";
  const full = chatFullTime(m.created_at);
  const menu = mine ? "" : kebab(`<button type="button" data-rep="${esc(m.id)}">Report message</button>`, `Message actions for ${who}`);
  return `<div class="gm ${mine ? "mine" : "other"}${first ? " first" : ""}${last ? " last" : ""}" data-gmid="${esc(m.id)}">
    <span class="gav">${first ? avatar(m.author || "?", "sm") : ""}</span>
    <div class="gcol">${!mine && first ? `<div class="who">${esc(who)}</div>` : ""}
      <div class="gline"><div class="gbubble" title="${esc(full)}"><span class="vh">${esc(who)}, ${esc(full)}: </span>${esc(m.body)}</div>${menu}</div>
    </div></div>`;
}
function renderChatMessages(ms, mode) {
  const list = $("#gmsgs");
  const before = CHAT && CHAT.gid === OPEN_GROUP ? new Set(CHAT.ms.map((m) => m.id)) : null;
  const stay = mode === "keep" && !chatAtLatest(list), top = list.scrollTop;
  CHAT = { gid: OPEN_GROUP, ms };
  const items = chatLayout(ms, ME?.user.user_id);
  list.innerHTML = items.map((x) => x.kind === "stamp"
    ? `<div class="gstamp" aria-hidden="true"><time datetime="${esc(x.iso)}">${esc(x.label)}</time></div>` : chatMessageHtml(x)).join("")
    || `<div class="empty">No messages yet.${GROUPS[OPEN_GROUP]?.joined ? " Start the conversation below." : ""}</div>`;
  if (!stay) { chatToLatest(); return; }
  list.scrollTop = top;                                      // reading older messages: stay there
  if (before && ms.some((m) => !before.has(m.id))) $("#glatest").dataset.fresh = "1";
  chatLatestButton();
}
function chatFooterHtml(g) {
  return g.joined
    ? `<form class="gcomposer" id="gform" novalidate>
        <textarea id="gmsg" rows="1" maxlength="2000" placeholder="Write a message" aria-label="Write a message" aria-describedby="gerr"></textarea>
        <button id="gsend" type="submit" disabled>${icon("send")}<span>Send</span></button></form>
      <div id="gerr" class="formerr hidden" role="alert"></div>`
    : `<div class="row gjoinrow"><button class="block" id="gjoin" type="button">Join to post</button></div>`;
}
const enterSends = () => matchMedia("(hover: hover) and (pointer: fine)").matches;   // desktop; phones keep Enter for new lines
function chatSyncComposer() {
  const ta = $("#gmsg");
  if (!ta) return;
  ta.style.height = "auto";
  ta.style.height = `${Math.min(ta.scrollHeight, 132)}px`;
  $("#gsend").disabled = CHAT_SENDING || !ta.value.trim();
}
function wireChatFooter(gid) {
  const g = GROUPS[gid] || {};
  $("#gchat").dataset.joined = g.joined ? "1" : "";
  if (!g.joined) {
    $("#gjoin").onclick = () => busy($("#gjoin"), "Joining", async () => {
      try { await api(`/api/groups/${gid}/join`, { method: "POST" }); toast("Joined.", "ok"); loadGroups(); } catch (e) { toast(e.message); }
    });
    return;
  }
  const ta = $("#gmsg");
  ta.addEventListener("input", () => { $("#gerr").classList.add("hidden"); chatSyncComposer(); });
  ta.addEventListener("keydown", (e) => {
    // Enter sends on a desktop; Shift+Enter, an input method composing text, or a phone keyboard adds a new line
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229 || !enterSends()) return;
    e.preventDefault();
    sendChat(gid);
  });
  $("#gform").onsubmit = (e) => { e.preventDefault(); sendChat(gid); };
}
async function sendChat(gid) {
  const ta = $("#gmsg"), btn = $("#gsend");
  const body = ta?.value.trim();
  if (!body || CHAT_SENDING) return;                         // nothing to send, or already sending: one message, once
  CHAT_SENDING = true;
  chatSyncComposer();
  btn.classList.add("sending");
  $("#gerr").classList.add("hidden");
  try {
    const m = await api(`/api/groups/${gid}/messages`, { method: "POST", body: JSON.stringify({ body }) });
    if (OPEN_GROUP !== gid || !$("#gmsgs")) return;
    ta.value = "";
    let ms;
    try { ms = (await api(`/api/groups/${gid}/messages`)).reverse(); }        // anything others posted meanwhile
    catch { ms = [...(CHAT?.ms || []), m]; }
    if (OPEN_GROUP !== gid || !$("#gmsgs")) return;
    if (!ms.some((x) => x.id === m.id)) ms.push(m);
    renderChatMessages(ms, "bottom");
  } catch (e) {
    if (OPEN_GROUP === gid && $("#gerr")) {
      $("#gerr").textContent = `Your message was not sent. ${e.message} Your text is still here, so you can try again.`;
      $("#gerr").classList.remove("hidden");
    }
  } finally {
    CHAT_SENDING = false;
    btn.classList.remove("sending");
    chatSyncComposer();
  }
}
async function openChat(gid, { reveal = false } = {}) {
  OPEN_GROUP = gid;
  const g = GROUPS[gid] || { name: "Group", joined: false };
  const box = $("#gchat");
  box.classList.remove("hidden");
  const same = box.dataset.gid === gid && $("#gmsgs");
  if (!same) { CHAT = null; box.innerHTML = `<div class="empty"><span class="spin"></span>Loading...</div>`; }
  box.dataset.gid = gid;
  if (reveal) box.scrollIntoView({ block: "nearest" });
  try {
    const ms = (await api(`/api/groups/${gid}/messages`)).reverse();
    // another group was opened while this one loaded (preview one, then join another): keep the newer one
    if (OPEN_GROUP !== gid) return;
    // group chat is community content: it shows only what members posted, never pet records
    if (!same || !$("#gmsgs")) {
      box.innerHTML = `<div class="gchat-head"><div class="grow"><div class="name" id="gchat_title">${esc(g.name)}</div>
          <div class="tiny muted">${esc(g.description || "")}</div></div>
          <button class="iconbtn" id="gclose" type="button" aria-label="Close chat">${icon("x")}</button></div>
        <div class="gmsgs-wrap"><div id="gmsgs" role="region" aria-labelledby="gchat_title" tabindex="0"></div>
          <button id="glatest" class="glatest hidden" type="button">${icon("chevD")}<span>Latest</span></button></div>
        <div id="gfoot">${chatFooterHtml(g)}</div>`;
      $("#gclose").onclick = closeChat;
      $("#gmsgs").addEventListener("scroll", chatLatestButton, { passive: true });
      $("#glatest").onclick = () => chatToLatest(true);
      $("#gmsgs").addEventListener("click", chatMessageClick);
      $("#gmsgs").addEventListener("scroll", closeChatMenus, { passive: true });
      wireChatFooter(gid);
    } else if (box.dataset.joined !== (g.joined ? "1" : "")) {      // joined from the preview: the composer replaces Join
      $("#gfoot").innerHTML = chatFooterHtml(g);
      wireChatFooter(gid);
    }
    renderChatMessages(ms, same ? "keep" : "bottom");
    if (reveal) box.scrollIntoView({ block: "nearest" });
  } catch (e) {
    if (OPEN_GROUP !== gid) return;
    CHAT = null;
    box.innerHTML = errBox(e, "retrychat");
    $("#retrychat").onclick = () => openChat(gid);
  }
}
// A message's menu is placed against the visible message list rather than its own bubble: it starts at the button
// and opens rightwards, moves left if it would cross the list's right edge, and opens upwards when there is no room
// below. It is position:fixed, so the scrolling list cannot clip it; scrolling the list closes it.
// The visible part of the list ends at the window's bottom or, on phones, at the top of the bottom tab bar.
const chatVisibleBottom = (list) => {
  const nav = $("nav.tabbar")?.getBoundingClientRect();
  return Math.min(list.bottom, innerHeight, nav && nav.height && nav.top > innerHeight / 2 ? nav.top : Infinity);
};
function placeChatMenu(btn, pop) {
  const list = $("#gmsgs").getBoundingClientRect(), b = btn.getBoundingClientRect(), m = 6;
  pop.classList.add("floating");
  const w = pop.offsetWidth, h = pop.offsetHeight;
  const left = Math.max(list.left, 0) + m, right = Math.min(list.right, innerWidth) - m;
  const top = Math.max(list.top, 0) + m, bottom = chatVisibleBottom(list) - m;
  const x = Math.max(left, Math.min(b.left, right - w));
  const below = b.bottom + 4, above = b.top - 4 - h;
  const y = below + h <= bottom ? below : above >= top ? above : Math.max(top, bottom - h);
  pop.style.left = Math.round(x) + "px";
  pop.style.top = Math.round(y) + "px";
  pop.dataset.scrollTop = $("#gmsgs").scrollTop;     // a scroll event that arrives late, with no movement, keeps it open
}
function closeChatMenus(e) {
  const at = $("#gmsgs")?.scrollTop ?? 0;
  $$("#gmsgs .menu .pop:not(.hidden)").forEach((p) => {
    if (e?.type === "scroll" && Math.abs(at - Number(p.dataset.scrollTop)) < 2) return;
    p.classList.add("hidden");
    p.previousElementSibling.setAttribute("aria-expanded", "false");
  });
}
addEventListener("resize", closeChatMenus);
// Report asks first, then hides the message
async function chatMessageClick(e) {
  if (e.target.closest("[data-menu]")) return;      // opened and placed by the document's menu handler
  const rep = e.target.closest("[data-rep]");
  if (!rep) return;
  const gid = OPEN_GROUP;
  if (!(await askConfirm("Report this message?", "It will be hidden for everyone until a moderator reviews it.", "Report", true))) return;
  try {
    await api(`/api/groups/messages/${rep.dataset.rep}/report`, { method: "POST" });
    toast("Reported. The message is hidden.", "ok");
    if (OPEN_GROUP === gid && CHAT) renderChatMessages(CHAT.ms.filter((m) => String(m.id) !== rep.dataset.rep), "keep");
  } catch (e) { toast(e.message); }
}

// Pet Care News: ZIP + search area (+ the selected pet, for ranking) -> /api/newsletter
// The search area starts at Near me; a choice the person makes is kept on this device.
const SCOPE_KEY = "betterpaws.newsScope";
const NEWS_SCOPES = ["near", "city", "state"];
let NEWS_SCOPE = NEWS_SCOPES.includes(recall(SCOPE_KEY)) ? recall(SCOPE_KEY) : "near";
const showScope = () => $$("#scope button").forEach((x) => {
  x.classList.toggle("on", x.dataset.scope === NEWS_SCOPE); x.setAttribute("aria-pressed", x.dataset.scope === NEWS_SCOPE);
});
showScope();
$$("#scope button").forEach((b) => b.onclick = () => {
  NEWS_SCOPE = b.dataset.scope;
  remember(SCOPE_KEY, NEWS_SCOPE);
  showScope();
  loadNews();
});
$("#zip").oninput = () => { $("#zip").dataset.touched = "1"; };
$("#loadnews").onclick = () => loadNews();
// locate: the browser asks for the person's location, the API turns it into a ZIP (rounded to ~1 km first)
$("#locbtn").onclick = () => {
  if (!navigator.geolocation) { toast("This browser cannot share your location. Enter a ZIP code."); return; }
  const b = $("#locbtn");
  b.classList.add("locating"); b.disabled = true;
  const done = () => { b.classList.remove("locating"); b.disabled = false; };
  navigator.geolocation.getCurrentPosition(async (pos) => {
    try {
      const r = await api(`/api/geo/zip?lat=${pos.coords.latitude}&lon=${pos.coords.longitude}`);
      $("#zip").value = r.zip; $("#zip").dataset.touched = "1";
      loadNews();
    } catch (e) { toast(e.message); }
    done();
  }, (err) => {
    toast(err.code === 1 ? "Location access is off for this site. Allow it in your browser settings, or enter a ZIP code."
      : "Could not find your location. Enter a ZIP code.");
    done();
  }, { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
};
onEnter($("#zip"), "#loadnews");
async function loadNews() {
  const zip = $("#zip").value.trim();
  if (!/^\d{5}$/.test(zip)) { toast("Enter a 5-digit ZIP code."); return; }
  $("#newslist").dataset.loaded = "1";
  // a cold search (nothing cached for this area) fetches and screens the news first: it can take several seconds
  $("#newslist").innerHTML = `<div class="card empty"><span class="spin"></span>Finding and screening pet care news
    for this area. This can take a few seconds...</div>`;
  try {
    const pet = PET ? `&pet_id=${encodeURIComponent(PET.pet_id)}` : "";
    const r = await api(`/api/newsletter?zip=${encodeURIComponent(zip)}&scope=${encodeURIComponent(NEWS_SCOPE)}${pet}`, { timeout: 60000 });
    $("#place").innerHTML = `${icon("pin")}<span>${esc(r.area || `ZIP ${r.zip}`)}</span>`;
    const ago = newsAgo(r.updated_at);
    $("#newsupdated").textContent = ago && !r.stale ? `Updated ${ago}` : "";
    $("#newslist").innerHTML = newsHtml(r);
  } catch (e) {
    $("#newsupdated").textContent = "";
    $("#newslist").innerHTML = errBox(e, "retrynews");
    $("#retrynews").onclick = loadNews;
  }
}
// Google News carries no article image: a card shows the publisher's logo (served by the API, so the browser
// never calls a third party), or an icon for what the headline is about when there is no logo
function newsThumb(i) {
  const topic = icon(newsTopic(i.title));
  return i.logo ? `<div class="thumb logo"><img src="${esc(i.logo)}" alt="" loading="lazy" data-fallback="${esc(topic)}"></div>`
    : `<div class="thumb">${topic}</div>`;
}
// A compact card: logo or topic icon, the headline (three lines; the full title on hover and for screen readers),
// up to three tags, then the publisher, date and a link to the original article
function newsCard(i, area) {
  const tags = newsTags(i, area).map((t) => `<span class="ntag ${t.kind}">${esc(t.label)}</span>`).join("");
  const meta = [i.source, shortDate(i.published)].filter(Boolean).map(esc).join(" · ");
  return `<article class="card news${i.important ? " important" : ""}">
      <div class="nhead">${newsThumb(i)}<h4 class="ttl" title="${esc(i.title)}">${esc(i.title)}</h4></div>
      ${tags ? `<div class="ntags">${tags}</div>` : ""}
      <div class="nfoot"><span class="src">${meta}</span>
        <a class="srclink" href="${esc(i.link)}" target="_blank" rel="noopener"
          aria-label="Read source: ${esc(i.title)} (opens in a new tab)">Read source${icon("external")}</a></div></article>`;
}
const newsAgo = (iso) => {
  const when = relTime(iso);
  return when === "Yesterday" ? "yesterday" : /^[A-Z][a-z]{2} \d/.test(when) ? `on ${when}` : when;
};
function newsHtml(r) {
  if (r.status === "unavailable") {
    return `<div class="card empty">News sources cannot be reached right now. Please try again in a few minutes.</div>`;
  }
  const sect = (title, items, cls = "") => items.length
    ? `<section class="newssect ${cls}"><h3 class="sect">${title}</h3><div class="newsgrid">${items.map((i) => newsCard(i, r.area)).join("")}</div></section>` : "";
  const imp = (r.important || []).slice(0, 3);
  const note = r.stale
    ? `<div class="notice">News sources cannot be reached right now. Showing results last updated ${esc(newsAgo(r.updated_at))}.</div>` : "";
  // important articles are listed once: the API leaves them out of the other two sections
  const body = sect(`${icon("star")}Important updates`, imp, `imp n${imp.length}`)
    + sect("Health &amp; policy", r.updates || [])
    + sect("Local news &amp; events", r.local || []);
  return note + (body || `<div class="card empty">No relevant pet care news was found for ${esc(r.area || `ZIP ${r.zip}`)}
    right now.${r.scope !== "state" ? " Try Statewide for a wider search." : ""}</div>`);
}

// Home first: it loads ME and PET, which every other tab needs. The tab to restore is read before that, because
// opening Home remembers "home" and would overwrite it.
const savedTab = recall(TAB_KEY);
openTab("home", { load: false });
loadHome().then(() => {
  if (new URLSearchParams(location.search).get("tab") === "newsletter") { openTab("groups", { load: false }); setSub("news"); return; }
  if (savedTab && savedTab !== "home") openTab(savedTab);
});
