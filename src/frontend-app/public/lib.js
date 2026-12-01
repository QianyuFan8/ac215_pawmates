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
  const apiErrorMessage = (status, bodyText) => {
    let detail = bodyText;
    try { detail = JSON.parse(bodyText).detail ?? bodyText; } catch { /* not JSON */ }
    return `${status} - ${String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 200)}`;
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

  return { esc, fmt, apiErrorMessage, networkErrorMessage, errBox, RANK, canRole, attrs, answerHtml, sourcesHtml, clampRange };
})();

if (typeof module !== "undefined") module.exports = BP;
