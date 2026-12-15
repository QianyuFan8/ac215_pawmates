// The public sign-in page at phone, tablet and desktop sizes. Nothing here needs the API: /api/me answers 401 and
// /api/auth/config offers both sign-in methods, and Google's script is replaced by a stand-in that draws a
// 40 px button of the requested width, so the layout is measured without a Google account or network.
// Runs in the "desktop" project only, since it sets its own viewport sizes.
import { expect, test } from "@playwright/test";

const SIZES = [
  // width, height, whether everything (headline, sign-in, artwork, all four features) should fit the first screen
  [1440, 900, true],
  [1366, 768, true],
  [1024, 768, false],
  [768, 1024, false],
  [390, 844, false],
];

test.beforeEach(async ({ page }) => {
  test.skip(test.info().project.name !== "desktop", "sets its own viewport sizes");
  await page.route("**/api/**", (r) => {
    const url = r.request().url();
    if (url.endsWith("/api/auth/config")) {
      return r.fulfill({ status: 200, contentType: "application/json",
        body: JSON.stringify({ mode: "google", google_client_id: "test-client.apps.googleusercontent.com" }) });
    }
    return r.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Not signed in" }) });
  });
  await page.route("https://accounts.google.com/gsi/client", (r) => r.fulfill({ status: 200, contentType: "text/javascript",
    body: `window.google = { accounts: { id: { initialize() {}, renderButton(el, o) {
      const b = document.createElement("div"); b.className = "fake-gsi"; b.style.width = o.width + "px"; b.style.height = "40px";
      el.appendChild(b); } } } };` }));
});

const box = (page, sel) => page.locator(sel).first().boundingBox();

for (const [w, h, fits] of SIZES) {
  test(`${w}x${h}: sign-in is one column, before the artwork, and nothing scrolls sideways`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await expect(page.locator("#login")).toBeVisible();
    await expect(page.locator(".fake-gsi")).toBeVisible();

    // one column: email, password, the two actions, "or", Google - each below the last, left edges aligned
    const [email, pass, submit, or, google] = await Promise.all(
      ["#loginemail", "#loginpassword", "#passwordsubmit", ".ordiv", "#gbtn"].map((s) => box(page, s)));
    expect(pass.y).toBeGreaterThan(email.y + email.height - 1);
    expect(submit.y).toBeGreaterThan(pass.y + pass.height - 1);
    expect(or.y).toBeGreaterThan(submit.y + submit.height - 1);
    expect(google.y).toBeGreaterThan(or.y + or.height - 1);
    expect(Math.abs(submit.x - email.x)).toBeLessThan(2);
    expect(Math.abs(google.x - email.x)).toBeLessThan(2);
    await expect(page.locator(".ordiv")).toHaveText("or");

    // the sign-in form comes before the artwork, and its fields are on the first screen
    const hero = await box(page, "#login .hero");
    expect(hero.y + 1).toBeGreaterThan((await box(page, ".login-card")).y);
    expect(pass.y + pass.height).toBeLessThanOrEqual(h);

    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    await expect(page.locator(".lfeatures li")).toHaveCount(4);
    await expect(page.locator('#login .legal a[href="privacy.html"]')).toBeVisible();
    await expect(page.locator('#login .legal a[href="terms.html"]')).toBeVisible();

    if (w >= 1024) {
      // desktop: the headline spans both columns in at most two lines; the card sits beside the artwork
      const h1 = page.locator(".lhead h1");
      const lines = await h1.evaluate((el) => Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)));
      expect(lines).toBeLessThanOrEqual(2);
      const card = await box(page, ".login-card");
      expect(hero.x).toBeGreaterThan(card.x + card.width);
      expect((await box(page, ".lhead h1")).width).toBeGreaterThan(card.width + hero.width);
      // the four features share one row, at one height
      const feats = await page.locator(".lfeatures li").evaluateAll((els) => els.map((e) => e.getBoundingClientRect()));
      expect(new Set(feats.map((f) => Math.round(f.top))).size).toBe(1);
      expect(new Set(feats.map((f) => Math.round(f.height))).size).toBe(1);
    }
    if (fits) {
      const last = await box(page, ".lfeatures li:last-child");
      expect(last.y + last.height).toBeLessThanOrEqual(h);
      expect(hero.y + hero.height).toBeLessThanOrEqual(h);
    }
  });
}

test("Create an account still switches the same form to registration", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/");
  await page.click("#registertoggle");
  await expect(page.locator("#logintitle")).toHaveText("Create a BetterPaws account");
  await expect(page.locator("#passwordsubmit")).toHaveText("Create account");
  await expect(page.locator("#loginpassword")).toHaveAttribute("autocomplete", "new-password");
  await page.click("#registertoggle");
  await expect(page.locator("#logintitle")).toHaveText("Sign in to BetterPaws");
});
