// Responsive layout: one app at every width. Phones keep the bottom tab bar; tablets get a navigation rail;
// desktops get a labelled sidebar. These tests pin the navigation each width shows, that no screen scrolls
// sideways, that exactly one Settings control is offered, and that resizing keeps the app's state.
//
// They set their own viewport sizes, so they run in the "desktop" project only (the "mobile" project emulates a
// touch phone, which a resize to 1920px would contradict). The phone layout itself is also covered by every other
// spec in the "mobile" project.
import { expect, test } from "@playwright/test";

const TABS = ["home", "record", "report", "ask", "groups"];
const SIZES = [
  // width, height, the navigation it should show
  [390, 844, "bottom bar"],
  [768, 1024, "rail"],
  [1024, 768, "sidebar"],
  [1280, 800, "sidebar"],
  [1440, 900, "sidebar"],
  [1920, 1080, "sidebar"],
];

test.beforeEach(() => test.skip(test.info().project.name !== "desktop", "sets its own viewport sizes"));

const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

for (const [w, h, kind] of SIZES) {
  test(`${w}x${h}: ${kind}, no screen scrolls sideways, one Settings control`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await expect(page.locator("#profile .profile")).toBeVisible();

    const nav = await page.locator("nav.tabbar").boundingBox();
    if (kind === "bottom bar") {
      expect(nav.width).toBeGreaterThan(nav.height);
      expect(Math.round(nav.y + nav.height)).toBe(h);                     // pinned to the bottom edge
    } else {
      expect(nav.height).toBeGreaterThan(nav.width);
      expect(nav.x).toBe(0);                                              // down the left edge
    }
    // the wordmark is the desktop sidebar's only; the rail shows the mark alone, the phone neither
    await expect(page.locator(".navbrand span")).toBeVisible({ visible: kind === "sidebar" });

    // one Settings control, wherever it is, and it opens the sheet with the caregiver switcher
    const settings = page.locator("#settingsbtn:visible, #navsettings:visible");
    await expect(settings).toHaveCount(1);
    await settings.click();
    await expect(page.locator("#usersel")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator("#settingssheet")).toBeHidden();

    for (const tab of TABS) {
      await page.locator(`nav button[data-tab="${tab}"]`).click();
      await expect(page.locator(`#${tab}`)).toBeVisible();
      await expect(page.locator(`nav button[data-tab="${tab}"]`)).toHaveClass(/\bon\b/);
      expect(await sideways(page), `${tab} scrolls sideways at ${w}px`).toBeLessThanOrEqual(0);
    }
    // the Ask box is on screen without scrolling the page
    await page.locator('nav button[data-tab="ask"]').click();
    await expect(page.locator("#question")).toBeInViewport();
  });
}

test("resizing between phone and desktop keeps the open screen, the pet and the layout's navigation", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  const pet = await page.locator("#profile .pname").first().textContent();
  await page.locator('nav button[data-tab="record"]').click();
  await expect(page.locator("#record")).toBeVisible();

  for (const [w, h] of [[390, 844], [820, 1180], [1920, 1080], [1280, 800]]) {
    await page.setViewportSize({ width: w, height: h });
    await expect(page.locator("#record")).toBeVisible();                   // no reload: still on Record
    await expect(page.locator('nav button[data-tab="record"]')).toHaveClass(/\bon\b/);
    expect(await sideways(page), `Record scrolls sideways at ${w}px`).toBeLessThanOrEqual(0);
  }
  await page.locator('nav button[data-tab="home"]').click();
  await expect(page.locator("#profile .pname").first()).toHaveText(pet);    // same pet
});

test("on wide screens a page opens as a panel beside the app, with the app dimmed behind it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  await page.click("#accessbtn");                                           // Manage Access, a full-height page
  const sheet = page.locator("#accesssheet");
  await expect(sheet).toBeVisible();
  // measured once its slide-in has finished (it enters from 28px to the right)
  const rightEdge = async () => { const b = await sheet.boundingBox(); return Math.round(b.x + b.width); };
  await expect.poll(rightEdge).toBe(1440);                                 // on the right edge
  expect((await sheet.boundingBox()).width).toBeLessThan(900);             // a panel, not the whole window
  await expect(page.locator(".sheet-dim")).toBeVisible();
  await page.locator(".sheet-dim").click({ position: { x: 400, y: 450 } }); // a click on the dim closes it
  await expect(sheet).toBeHidden();
});

test("wide screens: a suggested question fills the question box for review, and sends nothing", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  await page.locator('nav button[data-tab="ask"]').click();
  const first = page.locator("#askempty .sug").first();                     // a fresh browser opens an empty conversation
  await expect(page.locator("#askempty .sug")).toHaveCount(4);
  const text = await first.textContent();
  await first.click();
  await expect(page.locator("#question")).toHaveValue(text);
  await expect(page.locator("#question")).toBeFocused();
  await expect(page.locator("#chat .bubble")).toHaveCount(0);              // nothing was asked yet
  await page.setViewportSize({ width: 390, height: 844 });                  // phones: the sentence only, as before
  await expect(page.locator("#askempty .asksug")).toBeHidden();
  await expect(page.locator("#askempty")).toBeVisible();
});

// ------------------------------------------------------------------ account changes open Home
const stored = (page) => page.evaluate(() => ({ tab: localStorage.getItem("betterpaws.tab"),
  pet: localStorage.getItem("betterpaws.pet"), conv: localStorage.getItem("betterpaws.conv") }));

for (const [w, h] of [[1280, 800], [768, 1024]]) {
  test(`${w}px: switching caregiver from another screen opens Home, with nothing left from the last caregiver`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await expect(page.locator("#profile .profile")).toBeVisible();
    // Rita has Pepper open, a conversation and half a note typed on Record
    const pepper = await page.evaluate(() => fetch("/api/me").then((r) => r.json()).then((m) => m.pets.find((p) => p.name === "Pepper").pet_id));
    await page.evaluate((id) => { localStorage.setItem("betterpaws.pet", id); localStorage.setItem("betterpaws.conv", "c_stale"); }, pepper);
    await page.locator('nav button[data-tab="record"]').click();
    await page.fill("#typed", "half a note from Rita");
    await page.locator("#navsettings").click();                            // the rail's or sidebar's Settings
    await page.locator("#usersel").selectOption({ label: "Mia" });
    await expect(page.locator("#profile")).toContainText("Mia");
    await expect(page.locator('nav button[data-tab="home"]')).toHaveClass(/\bon\b/);
    await expect(page.locator("#home")).toBeVisible();
    const s = await stored(page);
    expect(s.pet, "Rita's open pet is not carried over").toBeNull();
    expect(s.conv, "Rita's conversation is not carried over").toBeNull();
    await expect(page.locator("#typed")).toHaveValue("");
    // Mia sees her own pet, not Rita's Pepper (Mia is not one of Pepper's caregivers)
    await expect(page.locator("#profile .pname").first()).not.toHaveText("Pepper");
  });
}

test("a refresh and a resize keep the open screen; only an account change resets it", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  await page.locator('nav button[data-tab="report"]').click();
  await page.reload();
  await expect(page.locator('nav button[data-tab="report"]')).toHaveClass(/\bon\b/);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator("#report")).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.locator('nav button[data-tab="report"]')).toHaveClass(/\bon\b/);
});

// ------------------------------------------------------------------ desktop Groups: discovery | taking part
test("desktop Groups: finding groups on the left, your groups and the open discussion on the right", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  await page.locator('nav button[data-tab="groups"]').click();
  await expect(page.locator("#glist [data-view]").first()).toBeVisible();
  const x = async (sel) => (await page.locator(sel).boundingBox()).x;
  const left = await x("#grp > .search");
  expect(await x("#grec")).toBe(left);
  expect(await x("#glist")).toBe(left);
  expect(await x("#gmine")).toBeGreaterThan(left + 200);                     // the right-hand column
  await expect(page.locator(".gchat-empty")).toBeVisible();                   // nothing open yet
  // preview a group you have not joined: it opens on the right, the lists stay where they are
  await page.locator("#glist [data-view]").first().click();
  await expect(page.locator("#gchat #gmsgs")).toBeVisible();                // the preview has loaded
  expect(await x("#gchat")).toBe(await x("#gmine"));
  await expect(page.locator(".gchat-empty")).toBeHidden();
  await expect(page.locator("#glist [data-view]").first()).toBeVisible();
  // join from Recommended: it moves to Your groups and its discussion opens; leave again to restore the seed
  const name = (await page.locator("#grec .li .name").first().textContent()).trim();
  await page.locator("#grec [data-join]").first().click();
  await expect(page.locator("#gmine")).toContainText(name);
  await expect(page.locator("#gchat")).toContainText(name);
  const mine = page.locator("#gmine .li", { hasText: name });
  await mine.locator("[data-menu]").click();
  await mine.locator("[data-leave]").click();
  await page.locator("#confirmdlg button[value=yes]").click();
  await expect(page.locator("#gmine")).not.toContainText(name);
});

// ------------------------------------------------------------------ Record calendar and saved records
test("desktop Record: the calendar and saved records follow confirmations and pet switches", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  // a pet of its own, so nothing recorded by other tests can turn this note into a duplicate
  const pet = await page.evaluate(() => fetch("/api/pets", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: `Zz layout ${Date.now().toString(36)}`, species: "cat" }) }).then((r) => r.json()));
  await page.evaluate((id) => localStorage.setItem("betterpaws.pet", id), pet.pet_id);
  await page.goto("/");
  await expect(page.locator("#profile .pname").first()).toHaveText(pet.name);
  await page.locator('nav button[data-tab="record"]').click();
  const calendar = page.locator(".rec-saved .record-calendar");
  await expect(calendar).toContainText("No saved records for this date.");
  await expect(page.locator(".rec-saved #savedbtn")).toBeVisible();
  const mark = `e2e${Date.now().toString(36)}`;
  await page.fill("#typed", `She vomited a hairball this morning ${mark}`);
  await page.click("#sendtext");
  const card = page.locator("#pending .card", { hasText: mark });
  await expect(card).toBeVisible();
  await card.locator('button[data-choice="confirm"]').click();
  const recordDate = calendar.getByRole("button", { name: /1 saved record$/ });
  await expect(recordDate).toBeVisible();
  await recordDate.click();
  await expect(calendar.locator(".ev")).toContainText(/vomit/i);
  await page.locator("#savedbtn").click();
  const timeline = page.locator("#savedsheet #timeline");
  await expect(timeline.locator(".ev")).toHaveCount(1);
  await page.locator("#savedsheet [data-close]").click();
  await page.locator("#petsel2").selectOption({ label: "Mimi" });
  await expect(page.locator("#petpickname")).toHaveText("Mimi");
  await page.locator("#savedbtn").click();
  await expect.poll(() => timeline.locator(".ev").count()).toBeGreaterThan(1);
});

test("Record calendar filters by date and Saved records opens the full list at every width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.locator("#profile .profile")).toBeVisible();
  const days = await page.evaluate(() => [12, 5].map((day) => new Date(2026, 10, day, 12).toISOString()));
  const events = days.map((date, i) => ({
    event_type: i ? "appetite" : "weight", occurred_start: date,
    evidence: [{ author: "Rita", message_id: `m${i}`, relation: "original" }],
  }));
  await page.route("**/api/pets/p_mimi/timeline?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    const start = query.get("start"), end = query.get("end");
    const records = start ? events.filter((event) => event.occurred_start >= start && event.occurred_start < end) : events;
    return route.fulfill({ json: records.slice(0, Number(query.get("limit"))) });
  });
  await page.locator('nav button[data-tab="record"]').click();
  await expect(page.locator("#calmonth")).toHaveText("November");
  await expect(page.locator("#calrecords .ev")).toHaveText("Weight Rita");
  const date = page.locator('#caldays [data-date="2026-11-05"]');
  await expect(date.locator(".calendar-dots > span")).toHaveCount(1);
  await date.click();
  await expect(date).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#calrecords .ev")).toHaveText("Appetite Rita");
  await page.locator("#calnext").click();
  await expect(page.locator("#calmonth")).toHaveText("December");
  await expect(page.locator("#calrecords")).toContainText("No saved records for this date.");
  await page.locator("#calprev").click();
  await expect(date.locator(".calendar-dots > span")).toHaveCount(1);
  await page.locator("#savedbtn").click();
  const sheet = page.locator("#savedsheet");
  await expect(sheet.locator("#timeline .ev")).toHaveCount(2);
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(sheet).toBeVisible();
  await sheet.locator("[data-close]").click();
  await expect(page.locator(".rec-saved .record-calendar")).toBeVisible();
  await page.locator("#savedbtn").click();
  await expect(sheet.locator("#timeline .ev")).toHaveCount(2);
});
