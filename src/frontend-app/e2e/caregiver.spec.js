// Collaborative caregiving, end to end in a real browser:
//   browser -> nginx (bp-frontend) -> FastAPI (bp-api) -> Postgres / bp-rag -> ChromaDB
//
// The stack runs offline: no LLM key and no Speech-to-Text, so the agent uses its rule-based extractor and
// Ask answers extractively. Every assertion here is on behaviour that is deterministic under those
// conditions - never on generated prose.
//
// Isolation. The database is shared by every test, both browser projects, retries and earlier runs, and the
// agent rightly treats "She vomited twice this morning" from two tests as the same episode. So each test
// that records notes first creates its own pet (through the API, as Rita, its owner), invites the other
// caregivers it needs, and asserts on that pet only: its timeline and queue hold nothing but this test's
// notes. Test pets are named "Zz e2e ..." so they sort after the seeded pets and never become the default.
// Playwright gives each test a fresh browser context, so the demo sign-in does not leak between tests.
import { expect, test } from "@playwright/test";

const PET_KEY = "betterpaws.pet";   // app.js remembers the open pet here

let n = 0;
const mark = () => `${Date.now().toString(36)}${(n++).toString(36)}`;

/** Seeded demo caregivers by display name -> user_id. */
async function demoUsers(page) {
  const us = await (await page.request.get("/api/demo/users")).json();
  return Object.fromEntries(us.map((u) => [u.display_name, u.user_id]));
}

/** An API call as a given demo caregiver (AUTH_MODE=demo trusts X-User-Id). Fails the test on an error. */
async function apiAs(page, userId, method, path, data) {
  const res = await page.request.fetch(`/api${path}`, { method, data, headers: { "x-user-id": userId } });
  expect(res.ok(), `${method} ${path} as ${userId}: ${res.status()} ${await res.text()}`).toBeTruthy();
  return res.status() === 204 ? null : res.json();
}

/**
 * A fresh pet owned by Rita, shared with the given caregivers: { Dan: "editor", Mia: "viewer" }.
 * Uses the real invite flow: Rita creates a code, the caregiver accepts it.
 */
async function newPet(page, share = {}) {
  const users = await demoUsers(page);
  const pet = await apiAs(page, users.Rita, "POST", "/pets", { name: `Zz e2e ${mark()}`, species: "cat" });
  for (const [who, role] of Object.entries(share)) {
    const inv = await apiAs(page, users.Rita, "POST", `/pets/${pet.pet_id}/invites`, { role });
    await apiAs(page, users[who], "POST", "/invites/accept", { code: inv.code });
  }
  return { ...pet, users };
}

/** Open the app on this pet, as whoever the browser is signed in as. */
async function openPet(page, pet) {
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [PET_KEY, pet.pet_id]);
  await page.goto("/");
  await expect(page.locator("#profile b").first()).toHaveText(pet.name);
}

/**
 * Close any sheet that is still open. The sheets are modal <dialog>s, so one left open sits over the
 * nav and swallows the click.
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

/**
 * Switch demo caregiver. The switcher is in the settings sheet, opened from the gear on Home (phone) or the
 * sidebar's Settings (tablet, desktop).
 * app.js answers the change with location.reload(), so this waits for the page to be the new caregiver's.
 * Like any account change it opens Home on the new caregiver's own first pet (nothing carries over from the last
 * caregiver), so a test that continues on a shared pet opens it with openPet().
 */
async function signInAs(page, displayName) {
  await openTab(page, "home");
  await page.locator("#settingsbtn:visible, #navsettings:visible").first().click();
  const sel = page.locator("#usersel");
  await expect(sel).toBeVisible();
  await sel.selectOption({ label: displayName });
  await expect(page.locator("#settingssheet")).toBeHidden();
  await expect(page.locator("#profile")).toContainText(displayName);
}

/** Switch pet with the switcher on Record (the native select laid over the pet's name). */
async function selectPet(page, pet) {
  await openTab(page, "record");
  await page.locator("#petsel2").selectOption(pet.pet_id);
  await expect(page.locator("#petpickname")).toHaveText(pet.name);
}

/** Type a note, send it, and wait for the agent to answer. */
async function recordNote(page, text) {
  await openTab(page, "record");
  await page.fill("#typed", text);
  await page.click("#sendtext");
  const out = page.locator("#agentout");
  await expect(out).toContainText("You said");
  await expect(out.locator(".bubble.me")).toContainText(text);
  await expect(out).not.toContainText("Something went wrong");
}

/** The pending card for a note (the card quotes the note). */
const pendingCard = (page, text) => page.locator("#pending .card.pend", { hasText: text });

async function resolvePending(page, text, choice) {
  const card = pendingCard(page, text);
  await expect(card).toBeVisible();
  await card.locator(`button[data-choice="${choice}"]`).click();
  await expect(card).toHaveCount(0);
}

/** The saved records sheet for the open pet. */
async function savedTimeline(page) {
  await openTab(page, "record");
  await page.locator("#savedbtn").click();
  const tl = page.locator("#timeline");
  await expect(tl).not.toContainText("Loading");
  return tl;
}

// the report's dates, in the browser's own calendar (what a caregiver would pick). The range starts a day
// early so a server in a time zone behind the browser's (CI runs the browser in UTC) still covers today.
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => ymd(new Date());
const yesterday = () => ymd(new Date(Date.now() - 86400000));

async function report(page, from, to) {
  await openTab(page, "report");
  await page.fill("#rfrom", from);
  await page.fill("#rto", to);
  await page.click("#mkreport");
  const rep = page.locator("#reportout");
  await expect(rep).not.toContainText("Building the report");
  await expect(rep).toContainText("Confirmed observations");
  return rep;
}

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("#profile b").first()).toBeVisible();
});

// ------------------------------------------------------------------ 1: confirm and persist
test("a recorded observation is pending first, then confirmed, and survives a reload", async ({ page }) => {
  const pet = await newPet(page);
  await openPet(page, pet);
  const note = "She vomited twice this morning.";
  await recordNote(page, note);

  // pending, and NOT yet in the saved records
  const card = pendingCard(page, note);
  await expect(card.getByRole("button", { name: "Confirm", exact: true })).toBeVisible();
  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(0);

  await openTab(page, "record");
  await resolvePending(page, note, "confirm");

  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
  await expect(timeline.locator(".ev")).toContainText(/vomit/i);

  await page.reload();
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
});

// ------------------------------------------------------------------ 2: dismiss
test("a dismissed observation leaves the pending queue and never becomes a record", async ({ page }) => {
  const pet = await newPet(page);
  await openPet(page, pet);
  const note = "She vomited once after dinner.";
  await recordNote(page, note);
  await resolvePending(page, note, "discard");

  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(0);

  await page.reload();
  await openTab(page, "record");
  await expect(pendingCard(page, note)).toHaveCount(0);
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(0);

  // and a report covering today cites nothing
  const rep = await report(page, yesterday(), today());
  await expect(rep.locator("a.cite")).toHaveCount(0);
});

// ------------------------------------------------------------------ 3: record -> report
test("a confirmed observation reaches the report for its own date and pet", async ({ page }) => {
  const pet = await newPet(page);
  await openPet(page, pet);
  const note = "She drank a lot of water today.";
  await recordNote(page, note);
  await resolvePending(page, note, "confirm");

  let rep = await report(page, yesterday(), today());
  // the contract is evidence links, not prose: the note must be reachable as a source
  await expect(rep.locator("a.cite").first()).toBeVisible();
  await expect(rep).toContainText(/water|drink/i);

  // a window that ends before today must not contain it
  rep = await report(page, "2026-09-21", "2026-10-01");
  await expect(rep.locator("a.cite")).toHaveCount(0);
});

// ------------------------------------------------------------------ 4: shared visibility + attribution
test("a second caregiver sees the first caregiver's confirmed record, still attributed to them", async ({ page }) => {
  const pet = await newPet(page, { Dan: "editor" });
  await openPet(page, pet);
  const note = "She ate all of her breakfast.";
  await recordNote(page, note);
  await resolvePending(page, note, "confirm");

  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
  await expect(timeline.locator(".ev .chip.cite")).toContainText("Rita");   // provenance of the original note

  await signInAs(page, "Dan");
  await openPet(page, pet);
  await expect(page.locator("#profile b").first()).toHaveText(pet.name);
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
  await expect(timeline.locator(".ev .chip.cite")).toContainText("Rita");   // NOT reattributed to the reader
});

// ------------------------------------------------------------------ 5: reconciliation
test("a repeat of the same episode is related to the first event rather than saved twice", async ({ page }) => {
  const pet = await newPet(page, { Dan: "editor" });
  await openPet(page, pet);
  const note = "She vomited twice this morning.";
  await recordNote(page, note);
  await resolvePending(page, note, "confirm");

  // the same episode again, from another caregiver: the agent must relate it to the existing event
  await signInAs(page, "Dan");
  await openPet(page, pet);
  await recordNote(page, note);
  await expect(page.locator("#agentout .tag").first()).not.toHaveText("Saved");   // "Saved" = a new event

  const timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
  // both caregivers are now cited on the one event
  await expect(timeline.locator(".ev .chip.cite")).toHaveCount(2);
  await expect(timeline.locator(".ev")).toContainText("Dan");
});

// ------------------------------------------------------------------ 6: a clarification, answered
test("a note the agent asks about is saved once the question is answered", async ({ page }) => {
  const pet = await newPet(page);
  await openPet(page, pet);
  const note = "She vomited the other day.";                   // no day: the agent asks which
  await recordNote(page, note);
  const card = pendingCard(page, note);
  await expect(card.getByRole("button", { name: "Answer", exact: true })).toBeVisible();
  await expect(card).toContainText("Which day");

  // the reply is the answer: it goes to the same entry (reply_to), and the event is saved, confirmed
  await card.locator("button[data-fix]").click();
  await expect(page.locator("#replyhint")).toBeVisible();
  await recordNote(page, "It was yesterday morning.");
  await expect(pendingCard(page, note)).toHaveCount(0);

  const timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
  await expect(timeline.locator(".ev")).toContainText(/vomit/i);
  const records = await apiAs(page, pet.users.Rita, "GET", `/pets/${pet.pet_id}/timeline`);
  expect(records[0].uncertain_fields).toEqual([]);
});

// ------------------------------------------------------------------ 7: a note with nothing to record
test("a note with nothing to record says so instead of looking saved", async ({ page }) => {
  const pet = await newPet(page);
  await openPet(page, pet);
  await recordNote(page, "She seems brighter today.");
  await expect(page.locator("#norecord")).toContainText("Nothing was saved");
  await expect(page.locator("#pending .card.pend")).toHaveCount(0);
  const timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(0);
});

// ------------------------------------------------------------------ 8: permissions
test("a viewer can read but not record, and the API refuses a direct write", async ({ page }) => {
  const pet = await newPet(page, { Mia: "viewer" });
  // one confirmed record for the viewer to read, written by the owner
  const r = await apiAs(page, pet.users.Rita, "POST", `/pets/${pet.pet_id}/observations/text`,
    { text: "She ate half of her dinner." });
  for (const it of r.items) await apiAs(page, pet.users.Rita, "POST", `/pets/${pet.pet_id}/pending/${it.pending_id}`, { choice: "confirm" });

  await signInAs(page, "Mia");
  await openPet(page, pet);

  // can read
  const timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);

  // controls are disabled, and the app says why
  await openTab(page, "record");
  await expect(page.locator("#typed")).toBeDisabled();
  await expect(page.locator("#sendtext")).toBeDisabled();
  await expect(page.locator("#readonly")).toBeVisible();
  await expect(page.locator("#readonly")).toContainText(/viewer|not add/i);

  // the backend refuses the same write the app would send, made with the viewer's own session (page.request
  // shares the page's cookies and sends the write as Mia)
  const text = `viewer should not be able to write ${mark()}`;
  const res = await page.request.post(`/api/pets/${pet.pet_id}/observations/text`, { data: { text } });
  expect(res.status()).toBe(403);

  // nothing was persisted by the rejected attempt
  const msgs = await (await page.request.get(`/api/pets/${pet.pet_id}/messages`)).text();
  expect(msgs).not.toContain(text);
  const pend = await (await page.request.get(`/api/pets/${pet.pet_id}/pending`)).text();
  expect(pend).not.toContain(text);
});

test("an editor can do what the viewer could not", async ({ page }) => {
  const pet = await newPet(page, { Dan: "editor" });
  await signInAs(page, "Dan");
  await openPet(page, pet);
  await openTab(page, "record");
  await expect(page.locator("#typed")).toBeEnabled();
  await expect(page.locator("#readonly")).toBeHidden();
  const note = "She vomited once after dinner.";
  await recordNote(page, note);
  await expect(pendingCard(page, note)).toBeVisible();
});

// ------------------------------------------------------------------ 9: multi-pet isolation
test("a record for one pet never appears under another, and switching back restores it", async ({ page }) => {
  const a = await newPet(page);
  const b = await newPet(page);
  await openPet(page, a);                                // a fresh load: the switcher lists both new pets
  const note = "She vomited twice this morning.";
  await recordNote(page, note);
  await resolvePending(page, note, "confirm");
  let timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);

  await selectPet(page, b);
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(0);
  await openTab(page, "record");
  await expect(pendingCard(page, note)).toHaveCount(0);

  // nor in the other pet's report for the same day
  const rep = await report(page, yesterday(), today());
  await expect(rep.locator("a.cite")).toHaveCount(0);

  await selectPet(page, a);
  timeline = await savedTimeline(page);
  await expect(timeline.locator(".ev")).toHaveCount(1);
});

// ------------------------------------------------------------------ 10: the classifier, through the UI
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

// ------------------------------------------------------------------ group discussion: who wrote what
test("group discussion: a message is mine on the right for its author and theirs on the left for another caregiver", async ({ page }, info) => {
  // each browser project uses its own group, which neither caregiver's recommendations include, so the runs never meet
  const [gid, name] = info.project.name === "mobile" ? ["g_picky", "Picky Eaters"] : ["g_diabetic", "Diabetic Cats"];
  const users = await demoUsers(page);
  await apiAs(page, users.Dan, "POST", `/groups/${gid}/join`);
  const text = `Fluids tip ${mark()}`;
  const openGroup = async (button) => {
    await openTab(page, "groups");
    await page.fill("#gsearch", name);
    await page.locator(`#gmine [data-open="${gid}"], #glist [data-view="${gid}"]`).filter({ visible: true }).first().click();
    await expect(page.locator("#gchat_title")).toContainText(name);
    if (button) await expect(page.locator(button)).toBeVisible();
  };
  try {
    await signInAs(page, "Dan");
    await openGroup("#gmsg");
    await page.fill("#gmsg", text);
    await page.click("#gsend");
    const own = page.locator("#gmsgs .gm", { hasText: text });
    await expect(own).toHaveClass(/\bmine\b/);
    await expect(own.locator(".who")).toHaveCount(0);
    await expect(page.locator("#gmsg")).toHaveValue("");

    await signInAs(page, "Rita");                                     // previews the group without joining
    await openGroup("#gjoin");
    const theirs = page.locator("#gmsgs .gm", { hasText: text });
    await expect(theirs).toHaveClass(/\bother\b/);
    await expect(theirs.locator(".who")).toHaveText("Dan");
    await expect(theirs.locator("[data-menu]")).toHaveCount(1);       // another caregiver's message can be reported
    await expect(page.locator("#gmsg")).toHaveCount(0);               // posting still needs membership
  } finally {
    await apiAs(page, users.Dan, "POST", `/groups/${gid}/leave`);
  }
});
