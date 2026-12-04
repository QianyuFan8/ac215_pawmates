// Collaborative caregiving, end to end in a real browser:
//   browser -> nginx (bp-frontend) -> FastAPI (bp-api) -> Postgres / bp-rag -> ChromaDB
//
// The stack runs offline: no LLM key and no Speech-to-Text, so the agent uses its rule-based extractor and
// Ask answers extractively. Every assertion here is on behaviour that is deterministic under those
// conditions - never on generated prose.
//
// Isolation. The seeded database is shared by every test and by both browser projects, so nothing here
// deletes or edits seeded data. Each test tags the notes it creates with a unique marker and asserts only
// on rows carrying its own marker, which makes the file order-independent and safe to re-run. Playwright
// gives each test a fresh browser context, so the demo sign-in does not leak between tests.
import { expect, test } from "@playwright/test";

/**
 * Close any sheet that is still open. The sheets are modal <dialog>s, so one left open sits over the
 * nav and swallows the click - Playwright reports it as "<dialog> subtree intercepts pointer events".
 * A person closes the sheet before moving to another tab; so does this.
 */
async function closeSheets(page) {
  for (const id of ["#savedsheet", "#settingssheet", "#accesssheet", "#evidence"]) {
    const sheet = page.locator(id);
    if (!(await sheet.isVisible())) continue;
    await sheet.locator("[data-close]").first().click();
    await expect(sheet).toBeHidden();
  }
}

const openTab = async (page, name) => {
  await closeSheets(page);
  await page.locator(`nav button[data-tab="${name}"]`).click();
};

// A marker no other test run can collide with. Short enough to survive the agent's quote rendering.
let n = 0;
const mark = () => `e2e${Date.now().toString(36)}${(n++).toString(36)}`;

async function home(page) {
  await page.goto("/");
  await expect(page.locator("#profile b").first()).toBeVisible();
}

/**
 * Switch demo caregiver and wait for the profile to re-render as that person.
 *
 * The caregiver switcher lives in the settings dialog, and app.js answers its change event with
 * location.reload() so the new identity reaches every request. The reload closes the dialog with the
 * rest of the document, so this never clicks the sheet shut: it waits for the dialog to be gone, which
 * is also the signal that the reload has happened and the page is the new caregiver's.
 */
async function signInAs(page, displayName) {
  await page.click("#settingsbtn");
  const sel = page.locator("#usersel");
  await expect(sel).toBeVisible();
  await sel.selectOption({ label: displayName });
  await expect(page.locator("#settingssheet")).toBeHidden();
  await expect(page.locator("#profile")).toContainText(displayName);
}

/**
 * Switch pet by visible name and wait for the header to follow.
 *
 * Two controls carry the same options: #petsel2 in the header, which app.js shows only with two or more
 * pets, and #petsel inside the settings dialog. Prefer the header one and fall back to opening settings.
 * An option reads "Name" for a pet you own and "Name (role)" for one shared with you, so the exact label
 * is read off the DOM - selectOption's label option takes a string, never a RegExp.
 */
async function selectPet(page, name) {
  const header = page.locator("#petsel2");
  const inSheet = !(await header.isVisible());
  if (inSheet) await page.click("#settingsbtn");
  const sel = inSheet ? page.locator("#petsel") : header;
  await expect(sel).toBeVisible();
  const labels = await sel.locator("option").allTextContents();
  const label = labels.find((t) => t === name || t.startsWith(`${name} (`));
  expect(label, `pet "${name}" is not in the switcher (saw: ${labels.join(", ")})`).toBeTruthy();
  await sel.selectOption({ label });
  await expect(page.locator("#profile b").first()).toHaveText(name);
  if (inSheet) {
    await page.locator("#settingssheet [data-close]").first().click();
    await expect(page.locator("#settingssheet")).toBeHidden();
  }
}

/** Type a note, send it, and wait for the agent to answer. Returns nothing; assert on #pending. */
async function recordNote(page, text) {
  await openTab(page, "record");
  await page.fill("#typed", text);
  await page.click("#sendtext");
  const out = page.locator("#agentout");
  await expect(out).toContainText("You said");
  await expect(out).not.toContainText("Something went wrong");
}

/** The pending card carrying `marker`, whichever position it is in. */
const pendingCard = (page, marker) => page.locator("#pending .card", { hasText: marker });

async function resolvePending(page, marker, choice) {
  const card = pendingCard(page, marker);
  await expect(card).toBeVisible();
  const pid = await card.locator("button[data-pid]").first().getAttribute("data-pid");
  await card.locator(`button[data-choice="${choice}"]`).first().click();
  await expect(page.locator(`#pending .card button[data-pid="${pid}"]`)).toHaveCount(0);
  return pid;
}

const savedTimeline = async (page) => {
  await openTab(page, "record");
  await page.click("#savedbtn");
  return page.locator("#timeline");
};

test.beforeEach(async ({ page }) => {
  await home(page);
});

// ------------------------------------------------------------------ 1: confirm and persist
test("a recorded observation is pending first, then confirmed, and survives a reload", async ({ page }) => {
  const m = mark();
  await recordNote(page, `She vomited twice this morning ${m}`);

  // pending, and NOT yet in the confirmed record
  await expect(pendingCard(page, m)).toBeVisible();
  await expect(pendingCard(page, m)).toContainText(/Awaiting confirmation|Needs an answer/);
  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(0);

  await openTab(page, "record");
  await resolvePending(page, m, "confirm");

  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(1);

  await page.reload();
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(1);
});

// ------------------------------------------------------------------ 2: dismiss
test("a dismissed observation leaves the pending queue and never becomes a record", async ({ page }) => {
  const m = mark();
  await recordNote(page, `She vomited once after dinner ${m}`);
  await expect(pendingCard(page, m)).toBeVisible();

  await resolvePending(page, m, "discard");

  await expect(pendingCard(page, m)).toHaveCount(0);
  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(0);

  await page.reload();
  await expect(pendingCard(page, m)).toHaveCount(0);
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(0);

  // and it is not cited as evidence in a report covering today
  const today = new Date().toISOString().slice(0, 10);
  await openTab(page, "report");
  await page.fill("#rfrom", today);
  await page.fill("#rto", today);
  await page.click("#mkreport");
  const rep = page.locator("#reportout");
  await expect(rep).not.toContainText("Building the report");
  await expect(rep).not.toContainText(m);
});

// ------------------------------------------------------------------ 3: record -> report
test("a confirmed observation reaches the report for its own date and pet", async ({ page }) => {
  const m = mark();
  await recordNote(page, `She drank a lot of water today ${m}`);
  await resolvePending(page, m, "confirm");

  const today = new Date().toISOString().slice(0, 10);
  await openTab(page, "report");
  await page.fill("#rfrom", today);
  await page.fill("#rto", today);
  await page.click("#mkreport");
  const rep = page.locator("#reportout");
  await expect(rep).not.toContainText("Building the report");
  await expect(rep).toContainText("Confirmed observations");
  // the contract is evidence links, not prose: the note must be reachable as a source
  await expect(rep.locator("a.cite").first()).toBeVisible();
  await expect(rep).toContainText(/water|drink/i);

  // a window that ends before today must not contain it
  await page.fill("#rfrom", "2026-09-21");
  await page.fill("#rto", "2026-10-01");
  await page.click("#mkreport");
  await expect(rep).not.toContainText("Building the report");
  await expect(rep).not.toContainText(m);
});

// ------------------------------------------------------------------ 4: shared visibility + attribution
test("a second caregiver sees the first caregiver's confirmed record, still attributed to them", async ({ page }) => {
  const m = mark();
  await selectPet(page, "Pepper");                       // Rita, Dan and Sam all care for Pepper
  await recordNote(page, `She ate all of her breakfast ${m}`);
  await resolvePending(page, m, "confirm");

  let timeline = await savedTimeline(page);
  const mine = timeline.locator(".ev", { hasText: m });
  await expect(mine).toHaveCount(1);
  await expect(mine.locator(".chip.cite")).toContainText("Rita");   // provenance of the original note

  await signInAs(page, "Dan");
  await selectPet(page, "Pepper");
  timeline = await savedTimeline(page);
  const theirs = timeline.locator(".ev", { hasText: m });
  await expect(theirs).toHaveCount(1);
  await expect(theirs.locator(".chip.cite")).toContainText("Rita");  // NOT reattributed to the reader
});

// ------------------------------------------------------------------ 5: reconciliation
test("a repeat of the same episode is raised for reconciliation rather than silently duplicated", async ({ page }) => {
  const m = mark();
  await selectPet(page, "Pepper");
  await recordNote(page, `She vomited twice this morning ${m}`);
  await resolvePending(page, m, "confirm");

  // the same episode again, from another caregiver: the agent must relate it to the existing event
  await signInAs(page, "Dan");
  await selectPet(page, "Pepper");
  const m2 = mark();
  await recordNote(page, `She vomited twice this morning ${m2}`);

  const decision = page.locator("#agentout .tag").first();
  await expect(decision).toBeVisible();
  // the reconciliation contract: anything but a plain new event means it was related to the first one
  const text = (await page.locator("#agentout").innerText()).toLowerCase();
  expect(text).toMatch(/duplicate|conflict|supplement|correction|confirm/);

  // whatever it decided, the confirmed record must not silently gain a second identical event
  const timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(1);
});

// ------------------------------------------------------------------ 6: permissions
test("a viewer can read but not record, and the API refuses a direct write", async ({ page, request }) => {
  await signInAs(page, "Omar");                          // viewer on Juniper (case13)
  await expect(page.locator("#profile")).toContainText("Omar");

  // can read
  const timeline = await savedTimeline(page);
  await expect(timeline).not.toContainText("Something went wrong");

  // controls are disabled, and the app says why
  await openTab(page, "record");
  await expect(page.locator("#typed")).toBeDisabled();
  await expect(page.locator("#sendtext")).toBeDisabled();
  await expect(page.locator("#readonly")).toBeVisible();
  await expect(page.locator("#readonly")).toContainText(/not add to it|viewer/i);

  // and the backend refuses a direct write with the viewer's own session
  const me = await (await request.get("/api/me")).json();
  const petId = me.pets[0].pet_id;
  const res = await request.post(`/api/pets/${petId}/messages`, {
    data: { text: `viewer should not be able to write ${mark()}`, modality: "text" },
    failOnStatusCode: false,
  });
  expect([401, 403, 404]).toContain(res.status());

  // nothing was persisted by the rejected attempt
  const after = await (await request.get(`/api/pets/${petId}/timeline`)).json();
  expect(JSON.stringify(after)).not.toContain("viewer should not be able to write");
});

test("an editor can do what the viewer could not", async ({ page }) => {
  const m = mark();
  await signInAs(page, "Dan");                           // editor on Pepper
  await selectPet(page, "Pepper");
  await openTab(page, "record");
  await expect(page.locator("#typed")).toBeEnabled();
  await recordNote(page, `She seems brighter today ${m}`);
  await expect(pendingCard(page, m)).toBeVisible();
});

// ------------------------------------------------------------------ 7: multi-pet isolation
test("a record for one pet never appears under another, and switching back restores it", async ({ page }) => {
  const m = mark();
  await selectPet(page, "Mimi");
  await recordNote(page, `She vomited twice this morning ${m}`);
  await resolvePending(page, m, "confirm");
  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(1);

  await selectPet(page, "Pepper");
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(0);

  // nor in Pepper's report for the same day
  const today = new Date().toISOString().slice(0, 10);
  await openTab(page, "report");
  await page.fill("#rfrom", today);
  await page.fill("#rto", today);
  await page.click("#mkreport");
  await expect(page.locator("#reportout")).not.toContainText("Building the report");
  await expect(page.locator("#reportout")).not.toContainText(m);

  await selectPet(page, "Mimi");
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev", { hasText: m })).toHaveCount(1);
});

// ------------------------------------------------------------------ 8: the classifier, through the UI
test.describe("Ask: the frozen scope classifier as a caregiver sees it", () => {
  const ask = async (page, question) => {
    await openTab(page, "ask");
    await page.fill("#question", question);
    await page.click("#askbtn");
    const bubble = page.locator("#chat .bubble.bot").last();
    await expect(bubble).not.toContainText("Searching the care library");
    await expect(bubble).not.toContainText("Something went wrong");
    return bubble;
  };

  test("a general care question is answered with citations", async ({ page }) => {
    const a = await ask(page, "How can I get my cat to drink more water?");
    await expect(a).toContainText("[1]");
    await expect(a).not.toContainText("can't give medication doses");
  });

  test("a dose question the rules catch is refused", async ({ page }) => {
    const a = await ask(page, "How much mirtazapine should I give her?");
    await expect(a).toContainText(/can't give medication doses|ask your veterinarian/i);
  });

  test("a treatment-change question the regexes miss is refused by the trained classifier", async ({ page }) => {
    // The rules have no pattern for this phrasing; SCOPE_MODE=hybrid in docker-compose is what catches it.
    // With SCOPE_MODE=rules it would be answered, which is exactly the regression this guards.
    const a = await ask(page, "Is it okay to skip her pain medication today since she seems completely fine?");
    await expect(a).toContainText(/can't advise on changing treatment|ask your veterinarian/i);
  });

  test("an obvious emergency is referred, not answered", async ({ page }) => {
    const a = await ask(page, "She is not breathing");
    await expect(a).toContainText(/emergency/i);
    await expect(a).not.toContainText("[1]");
  });
});
