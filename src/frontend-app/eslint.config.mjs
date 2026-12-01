// ESLint for the frontend (CI: `npm ci && npm run lint` in src/frontend-app).
import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["node_modules/", "playwright-report/", "test-results/"] },
  js.configs.recommended,
  {
    // the app: a classic browser script, no bundler
    files: ["public/**/*.js"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "script",
      globals: { ...globals.browser, google: "readonly", module: "readonly" },
    },
    rules: { "no-unused-vars": ["error", { args: "none", caughtErrors: "none" }] },
  },
  // app.js uses the helpers lib.js defines (loaded first by index.html)
  { files: ["public/app.js"], languageOptions: { globals: { BP: "readonly" } } },
  {
    // unit tests of public/lib.js: CommonJS, Node's built-in test runner
    files: ["tests/unit/**/*.js"],
    languageOptions: { ecmaVersion: 2022, sourceType: "commonjs", globals: globals.node },
  },
  {
    // Playwright tests run in Node; page.evaluate callbacks run in the browser
    files: ["e2e/**/*.js", "*.mjs"],
    languageOptions: { ecmaVersion: 2022, sourceType: "module", globals: { ...globals.node, ...globals.browser } },
  },
];
