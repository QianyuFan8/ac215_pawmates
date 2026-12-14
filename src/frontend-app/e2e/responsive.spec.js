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
  await page.locator('nav button[data-tab="record"]').click();
  await page.click("#savedbtn");
  const sheet = page.locator("#savedsheet");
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
