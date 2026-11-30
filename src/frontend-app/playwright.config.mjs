// End-to-end (system) tests: a real browser against the whole stack started by `docker compose up`.
// Run: docker compose up -d --build frontend case-ingest, then `npm run test:e2e` in src/frontend-app.
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  expect: { timeout: 30_000 },
  workers: 1,                   // the tests share one seeded database
  retries: process.env.CI ? 1 : 0,
  // CI: the JUnit file feeds the summary on the run page (tools/ci_summary.py)
  reporter: process.env.CI
    ? [["list"], ["html", { open: "never" }], ["junit", { outputFile: "../../reports/e2e-playwright.xml" }]]
    : "list",
  use: {
    baseURL: process.env.BASE_URL || "http://localhost:8080",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
});
