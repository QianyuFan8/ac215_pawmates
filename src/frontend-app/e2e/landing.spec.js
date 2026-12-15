// The public sign-in page at phone, tablet and desktop sizes. Nothing here needs the API: /api/me answers 401 and
// /api/auth/config offers both sign-in methods, and Google's script is replaced by a stand-in that draws a
// 40 px button of the requested width, so the layout is measured without a Google account or network.
// Runs in the "desktop" project only, since it sets its own viewport sizes.
import { expect, test } from "@playwright/test";

const SIZES = [
  // browser viewport width, height, whether the headline, sign-in card and all four features fit the first screen
  [1280, 650, true],
  [1366, 650, true],
  [1440, 800, true],
  [1920, 1080, true],
  [1024, 768, true],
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
  test(`${w}x${h}: element positions of the sign-in page`, async ({ page }) => {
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

    // the artwork never comes before the sign-in form (beside it from 1024 px, below it on smaller screens),
    // and the form's fields are on the first screen
    const hero = await box(page, "#login .hero");
    if (w < 1024) expect(hero.y).toBeGreaterThan((await box(page, ".login-card")).y);
    expect(pass.y + pass.height).toBeLessThanOrEqual(h);

    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0);
    await expect(page.locator(".lfeatures li")).toHaveCount(4);
    await expect(page.locator('#login .legal a[href="privacy.html"]')).toBeVisible();
    await expect(page.locator('#login .legal a[href="terms.html"]')).toBeVisible();

    // Google's button (the stand-in draws exactly what renderButton was asked for): 40 px high, as wide as its
    // container allows up to Google's 400 px limit, and centred under the email field (the same width as it, up to 400 px)
    const gsi = await box(page, ".fake-gsi");
    const gbtnWidth = await page.locator("#gbtn").evaluate((el) => el.clientWidth);
    expect(gsi.height).toBe(40);
    expect(Math.abs(gsi.width - Math.min(400, gbtnWidth))).toBeLessThanOrEqual(1);
    expect(Math.abs(gsi.x + gsi.width / 2 - (email.x + email.width / 2))).toBeLessThan(2);   // centred under the field
    expect(Math.abs(gsi.width - Math.min(400, email.width))).toBeLessThanOrEqual(1);            // full width up to 400 px

    const card = await box(page, ".login-card");
    const feats = await page.locator(".lfeatures li").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().toJSON()));
    if (w >= 1024) {
      // left column: the headline and introduction sit directly above the card, no wider than it
      for (const sel of [".lhead h1", ".lsub"]) {
        const t = await box(page, sel);
        expect(Math.abs(t.x - card.x)).toBeLessThan(2);
        expect(t.width).toBeLessThanOrEqual(card.width + 1);
        expect(t.y + t.height).toBeLessThanOrEqual(card.y);
      }
      // right column: the artwork starts level with the headline, then the features in a 2 x 2 grid below it
      const h1 = await box(page, ".lhead h1");
      expect(hero.x).toBeGreaterThan(card.x + card.width);
      expect(Math.abs(hero.y - h1.y)).toBeLessThan(8);
      expect(new Set(feats.map((f) => Math.round(f.top))).size).toBe(2);
      expect(new Set(feats.map((f) => Math.round(f.left))).size).toBe(2);
      for (const f of feats) {
        expect(f.left).toBeGreaterThan(card.x + card.width);
        expect(f.top).toBeGreaterThanOrEqual(hero.y + hero.height);
      }
    }
    if (fits) {
      const lastFeature = Math.max(...feats.map((f) => f.bottom));
      expect((await box(page, ".lhead h1")).y).toBeGreaterThanOrEqual(0);
      expect(card.y + card.height).toBeLessThanOrEqual(h);
      expect(lastFeature).toBeLessThanOrEqual(h);
      // the two columns end close together
      expect(Math.abs(lastFeature - (card.y + card.height))).toBeLessThanOrEqual(40);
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
