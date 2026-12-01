// Frontend unit tests: the pure helpers in public/lib.js, run with Node's built-in test runner
// (`npm run test:unit`, no browser, no server). The browser-level behaviour is covered by e2e/app.spec.js.
const { describe, test } = require("node:test");
const assert = require("node:assert/strict");
const BP = require("../../public/lib.js");

describe("esc: server text is escaped before it becomes HTML", () => {
  test("escapes the HTML special characters", () => {
    assert.equal(BP.esc(`<img src=x onerror="alert(1)"> & co`), "&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; co");
  });
  test("null and undefined become an empty string, numbers are kept", () => {
    assert.equal(BP.esc(null), "");
    assert.equal(BP.esc(undefined), "");
    assert.equal(BP.esc(42), "42");
  });
});

describe("fmt: timestamps", () => {
  test("a bad date says so instead of 'Invalid Date'", () => {
    assert.equal(BP.fmt("not a date"), "unknown time");
  });
  test("a valid ISO time is formatted with the day and time", () => {
    const s = BP.fmt("2026-03-04T09:05:00Z");
    assert.notEqual(s, "unknown time");
    assert.match(s, /\d/);
  });
});

describe("apiErrorMessage: failed responses become one readable line", () => {
  test("FastAPI's {detail} is unwrapped", () => {
    assert.equal(BP.apiErrorMessage(503, JSON.stringify({ detail: "The care library is unavailable" })),
      "503 - The care library is unavailable");
  });
  test("a structured detail (validation errors) is shown as JSON", () => {
    const msg = BP.apiErrorMessage(422, JSON.stringify({ detail: [{ loc: ["body", "question"], msg: "field required" }] }));
    assert.match(msg, /^422 - \[\{"loc"/);
  });
  test("a non-JSON body is shown as it is", () => {
    assert.equal(BP.apiErrorMessage(500, "boom"), "500 - boom");
  });
  test("long bodies are cut to 200 characters", () => {
    assert.equal(BP.apiErrorMessage(502, "x".repeat(1000)), "502 - " + "x".repeat(200));
  });
});

describe("networkErrorMessage: fetch failures", () => {
  test("a timeout names the wait in seconds", () => {
    assert.match(BP.networkErrorMessage("AbortError", 45000), /No answer after 45s/);
  });
  test("an unreachable server points at the api container", () => {
    assert.match(BP.networkErrorMessage("TypeError", 25000), /Cannot reach the server/);
  });
  test("other errors are passed through unchanged (null)", () => {
    assert.equal(BP.networkErrorMessage("Error", 25000), null);
  });
});

describe("errBox: the error card", () => {
  test("shows the escaped message", () => {
    const h = BP.errBox(new Error("<b>bad</b>"));
    assert.match(h, /Something went wrong/);
    assert.match(h, /&lt;b&gt;bad&lt;\/b&gt;/);
    assert.doesNotMatch(h, /Try again/);
  });
  test("adds a Try again button when given a retry id", () => {
    assert.match(BP.errBox(new Error("x"), "retryhome"), /<button class="ghost" id="retryhome">Try again<\/button>/);
  });
});

describe("canRole: what the UI lets each caregiver do", () => {
  test("owner > editor > viewer", () => {
    assert.ok(BP.canRole("owner", "editor"));
    assert.ok(BP.canRole("editor", "editor"));
    assert.ok(!BP.canRole("viewer", "editor"));
    assert.ok(BP.canRole("viewer", "viewer"));
    assert.ok(!BP.canRole("editor", "owner"));
  });
  test("no pet or an unknown role can do nothing", () => {
    assert.ok(!BP.canRole(undefined, "viewer"));
    assert.ok(!BP.canRole("stranger", "viewer"));
  });
});

describe("attrs: event attributes as tags", () => {
  test("one escaped tag per scalar attribute, nested objects left out", () => {
    assert.equal(BP.attrs({ amount: "small", note: "<x>", detail: { a: 1 } }),
      '<span class="tag">amount: small</span><span class="tag">note: &lt;x&gt;</span>');
  });
  test("missing attributes render nothing", () => {
    assert.equal(BP.attrs(undefined), "");
  });
});

describe("answerHtml: the Ask answer", () => {
  test("bullets, bold and line breaks are rendered", () => {
    assert.equal(BP.answerHtml("Try this:\n- a fountain\n* **wet food**"),
      "Try this:<br>&bull; a fountain<br>&bull; <b>wet food</b>");
  });
  test("HTML from the model is escaped, not run", () => {
    assert.equal(BP.answerHtml("<script>x</script> [1]"), "&lt;script&gt;x&lt;/script&gt; [1]");
  });
});

describe("sourcesHtml: the cited sources under an answer", () => {
  test("one numbered link per citation, opening in a new tab", () => {
    const h = BP.sourcesHtml([{ n: 1, url: "https://example.org/ckd", title: "CKD in cats", publisher: "Vet school" }]);
    assert.match(h, /\[1\] <a href="https:\/\/example.org\/ckd" target="_blank" rel="noopener">CKD in cats<\/a> - Vet school/);
  });
  test("a quote in a URL cannot break out of the attribute", () => {
    assert.match(BP.sourcesHtml([{ n: 1, url: 'https://x" onclick="y', title: "t", publisher: "p" }]), /href="https:\/\/x&quot; onclick=&quot;y"/);
  });
  test("no citations render nothing", () => {
    assert.equal(BP.sourcesHtml(undefined), "");
  });
});

describe("clampRange: the report's date range", () => {
  const max = "2026-11-30";
  test("a valid range is kept", () => {
    assert.deepEqual(BP.clampRange({ from: "2026-11-01", to: "2026-11-15", max }), { from: "2026-11-01", to: "2026-11-15" });
  });
  test("dates in the future are pulled back to today", () => {
    assert.deepEqual(BP.clampRange({ from: "2026-12-05", to: "2027-01-01", max }), { from: max, to: max });
  });
  test("from after to: the field the user just changed wins", () => {
    assert.deepEqual(BP.clampRange({ from: "2026-11-20", to: "2026-11-10", max }, "to"), { from: "2026-11-10", to: "2026-11-10" });
    assert.deepEqual(BP.clampRange({ from: "2026-11-20", to: "2026-11-10", max }, "from"), { from: "2026-11-20", to: "2026-11-20" });
  });
  test("an empty field is left empty", () => {
    assert.deepEqual(BP.clampRange({ from: "", to: "2026-11-10", max }), { from: "", to: "2026-11-10" });
  });
});
