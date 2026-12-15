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

describe("initials, ageText, humanize: profile and avatar text", () => {
  test("initials take the first letter of up to two words", () => {
    assert.equal(BP.initials("Rita Gomez"), "RG");
    assert.equal(BP.initials("alex"), "A");
    assert.equal(BP.initials("  "), "?");
    assert.equal(BP.initials(null), "?");
  });
  test("age counts whole years and respects the birthday", () => {
    const now = new Date(2026, 8, 21);                  // Sep 21 2026
    assert.equal(BP.ageYears("2014-09-21", now), 12);   // birthday today
    assert.equal(BP.ageYears("2014-09-22", now), 11);   // birthday tomorrow
    assert.equal(BP.ageText("2014-03-01", now), "12 years");
    assert.equal(BP.ageText("2025-03-01", now), "1 year");
    assert.equal(BP.ageText("2026-03-01", now), "under 1 year");
    assert.equal(BP.ageText(null, now), null);
    assert.equal(BP.ageText("2030-01-01", now), null);   // a future birth date is not an age
  });
  test("humanize turns codes into labels", () => {
    assert.equal(BP.humanize("sub_q_fluids"), "Sub q fluids");
    assert.equal(BP.humanize("owner"), "Owner");
    assert.equal(BP.humanize(""), "");
  });
});

describe("whyLabel: one short reason for a recommended group", () => {
  test("condition, life stage and support tags", () => {
    assert.equal(BP.whyLabel(["ckd", "senior"]), "Condition match");
    assert.equal(BP.whyLabel(["senior"]), "Life-stage interest");
    assert.equal(BP.whyLabel(["caregiver"]), "Support preference");
  });
  test("unknown tags and no tags still give a caption", () => {
    assert.equal(BP.whyLabel(["hiking"]), "Interest: Hiking");
    assert.equal(BP.whyLabel([]), "Suggested for you");
  });
});

describe("parseReport: the report Markdown read back into sections", () => {
  const md = [
    "# Visit report: Mimi",
    "Sep 21 - Oct 1, 2026 - generated 2026-10-20 21:53",
    "",
    "## Summary",
    "Mimi had 2 vomiting episodes logged over 11 days (Sep 21 – Oct 1). See itemized evidence below.",
    "",
    "### Confirmed observations",
    "**Vomiting** (2)",
    "- Mon Sep 21, ~8 PM: undigested food; white foam [m01][m03] _(revised 2x)_",
    "- Tue Sep 22: clear liquid, amount small [m05]",
    "**Weight** (1)",
    "- Sun Sep 27, ~8 AM: 9.1 pounds; -0.5 lb vs 9.6 lb on 2026-08-28 [m07]",
    "",
    "### Uncertainties",
    "- Water intake on Sep 29: amount bowls is uncertain (conflicting reports). [m09][m10]",
    "- Exact time of vomiting on Sep 22 is not known (caregiver said \"Tuesday morning\"). [m05]",
    "- Unresolved: Which meal was it? [m11]",
    "",
    "_Caregiver-reported observations; not a diagnosis._",
  ].join("\n");
  const r = BP.parseReport(md);
  test("title, period and summary", () => {
    assert.equal(r.title, "Visit report: Mimi");
    assert.equal(r.period, "Sep 21 - Oct 1, 2026");
    assert.match(r.summary, /2 vomiting episodes/);
    assert.equal(r.footer, "Caregiver-reported observations; not a diagnosis.");
  });
  test("observations grouped by section, with their cited notes", () => {
    assert.deepEqual(r.groups.map((g) => [g.section, g.count, g.items.length]), [["Vomiting", 2, 2], ["Weight", 1, 1]]);
    const first = r.groups[0].items[0];
    assert.equal(first.when, "Mon Sep 21, ~8 PM");
    assert.equal(first.text, "undigested food; white foam");
    assert.deepEqual(first.mids, ["m01", "m03"]);
    assert.deepEqual(first.notes, ["revised 2x"]);
  });
  test("uncertainties get a title and keep their sources", () => {
    assert.deepEqual(r.uncertainties.map((u) => u.title), ["Conflicting reports", "Exact time unknown", "Waiting for an answer"]);
    assert.deepEqual(r.uncertainties[0].mids, ["m09", "m10"]);
    assert.equal(r.uncertainties[2].text, "Which meal was it?");
  });
  test("open items without a question are titled by what they wait for, never 'None'", () => {
    const u = BP.parseReport(["### Uncertainties",
      "- Unresolved: Appetite (breakfast) is waiting for a caregiver to confirm it [m20]",
      "- Unresolved: Water intake (~2 bowls) disagrees with an earlier record and needs a decision [m21]",
      "- Unresolved: How much did she drink? [m22]"].join("\n")).uncertainties;
    assert.deepEqual(u.map((x) => x.title), ["Waiting for confirmation", "Conflicting reports", "Waiting for an answer"]);
    assert.equal(u[2].text, "How much did she drink?");                 // a genuine question still shows as asked
    assert.ok(u.every((x) => !/none/i.test(x.text)));
    assert.deepEqual(u.map((x) => x.mids[0]), ["m20", "m21", "m22"]);    // and keeps its source
  });
  test("'None recorded.' is not an uncertainty; empty input gives empty sections", () => {
    assert.deepEqual(BP.parseReport("### Uncertainties\n- None recorded.").uncertainties, []);
    assert.deepEqual(BP.parseReport("").groups, []);
  });
});

describe("whenLabel and shortDate: report and news dates", () => {
  test("a time becomes a part of the day", () => {
    assert.equal(BP.whenLabel("Mon Sep 21, ~8 PM"), "Sep 21 · Evening");
    assert.equal(BP.whenLabel("Tue Sep 22, ~7 AM"), "Sep 22 · Morning");
    assert.equal(BP.whenLabel("Tue Sep 22, 1:30-3 PM"), "Sep 22 · Afternoon");
    assert.equal(BP.whenLabel("Wed Sep 23, ~12 AM"), "Sep 23 · Night");
  });
  test("a day without a time keeps just the date; unknown text is kept", () => {
    assert.equal(BP.whenLabel("Tue Sep 29"), "Sep 29");
    assert.equal(BP.whenLabel("sometime"), "sometime");
  });
  test("RSS dates are shortened, bad ones dropped", () => {
    assert.equal(BP.shortDate("Mon, 28 Sep 2026 14:00:00 GMT"), "Sep 28");
    assert.equal(BP.shortDate(""), "");
    assert.equal(BP.shortDate("not a date"), "");
  });
});

describe("relTime: when a conversation was last used", () => {
  const now = new Date(2026, 11, 4, 15, 0);          // local time, Dec 4 2026 3 PM
  const ago = (ms) => new Date(now - ms).toISOString();
  test("minutes and hours today", () => {
    assert.equal(BP.relTime(ago(20 * 1000), now), "just now");
    assert.equal(BP.relTime(ago(5 * 60000), now), "5 min ago");
    assert.equal(BP.relTime(ago(3 * 3600000), now), "3 h ago");
  });
  test("yesterday, then a date, with the year only when it differs", () => {
    assert.equal(BP.relTime(new Date(2026, 11, 3, 23, 0).toISOString(), now), "Yesterday");
    assert.equal(BP.relTime(new Date(2026, 8, 21, 9, 0).toISOString(), now), "Sep 21");
    assert.equal(BP.relTime(new Date(2025, 8, 21, 9, 0).toISOString(), now), "Sep 21, 2025");
  });
  test("missing or bad timestamps give an empty string", () => {
    assert.equal(BP.relTime(null, now), "");
    assert.equal(BP.relTime("nope", now), "");
  });
});

// ---------------- generated pet avatars and photos ----------------
test("petHue: the same pet always gets the same palette slot", () => {
  assert.equal(BP.petHue("p_mimi"), BP.petHue("p_mimi"));
  for (const id of ["p_mimi", "p_oliver", "p_pepper", "", null, undefined, "p_小白"]) {
    const h = BP.petHue(id);
    assert.ok(Number.isInteger(h) && h >= 0 && h < BP.PET_HUES, `${id} -> ${h}`);
  }
  const slots = new Set(Array.from({ length: 40 }, (_, i) => BP.petHue(`p_${i}`)));
  assert.ok(slots.size >= 6, "ids spread over the palette");
});

test("petInitial: one whole character, upper-cased, ? when there is no name", () => {
  assert.equal(BP.petInitial("Mimi"), "M");
  assert.equal(BP.petInitial("  oliver"), "O");
  assert.equal(BP.petInitial("小白"), "小");
  assert.equal(BP.petInitial("🐱 Tom"), "🐱");       // never half of a surrogate pair
  assert.equal(BP.petInitial(""), "?");
  assert.equal(BP.petInitial(null), "?");
});

test("speciesIcon: cat and dog have their own badge, anything else a paw", () => {
  assert.equal(BP.speciesIcon("cat"), "cat");
  assert.equal(BP.speciesIcon("Dog"), "dog");
  assert.equal(BP.speciesIcon("rabbit"), "paw");
  assert.equal(BP.speciesIcon(undefined), "paw");
});

test("photosFor: an item's photos in citation order, each once", () => {
  const by = { m01: ["img_a"], m02: ["img_b", "img_c"], m09: ["img_z"] };
  assert.deepEqual(BP.photosFor(["m02", "m01", "m02"], by), ["img_b", "img_c", "img_a"]);
  assert.deepEqual(BP.photosFor(["m05"], by), []);
  assert.deepEqual(BP.photosFor(["m01"], undefined), []);
});

test("isPhotoNote: the report's photo count note, nothing else", () => {
  assert.ok(BP.isPhotoNote("1 photo") && BP.isPhotoNote("3 photos"));
  assert.ok(!BP.isPhotoNote("revised 1x") && !BP.isPhotoNote("reported by Dan and Rita"));
});

test("parseReport keeps the photo note on an item", () => {
  const md = "### Confirmed observations\n**Vomiting** (1)\n- Mon Sep 21, ~8 PM: food [m01] _(2 photos)_";
  const it = BP.parseReport(md).groups[0].items[0];
  assert.deepEqual(it.mids, ["m01"]);
  assert.ok(it.notes.some(BP.isPhotoNote));
});

// ---------------- saved records ----------------
describe("saved records: uncertain fields read as a disagreement, not a value", () => {
  const water = { event_type: "water_intake", time_certainty: "day", occurred_start: "2026-09-29T12:00:00-04:00",
    attributes: { basis: "refilled her water bowl twice", trend: "increased", amount_bowls: 2, amount_bowls_alternatives: [2, 1] },
    uncertain_fields: ["attributes.amount_bowls"] };
  test("eventFacts shows every reported value of an uncertain field, with plain labels", () => {
    assert.deepEqual(BP.eventFacts(water), [
      { key: "basis", label: "Based on", value: "refilled her water bowl twice", uncertain: false },
      { key: "trend", label: "Trend", value: "increased", uncertain: false },
      { key: "amount_bowls", label: "Bowls", value: "2 or 1", uncertain: true },
    ]);
  });
  test("a field is only shown as alternatives when it is marked uncertain", () => {
    const settled = { ...water, uncertain_fields: [] };
    assert.equal(BP.eventFacts(settled).find((f) => f.key === "amount_bowls").value, "2");
    assert.equal(BP.eventFacts({ attributes: { a: null, b: 0 } }).length, 1, "null hidden, 0 kept");
  });
  test("uncertainNote names the fields in words, never the storage path", () => {
    assert.equal(BP.uncertainNote(water), "Reports disagree on bowls. Both answers are kept, and the visit report shows both.");
    assert.match(BP.uncertainNote({ uncertain_fields: ["attributes.amount_bowls", "occurred_start"] }), /on bowls and the time\./);
    assert.equal(BP.uncertainNote({ uncertain_fields: [] }), "");
    assert.doesNotMatch(BP.uncertainNote(water), /attributes|_/);
  });
  test("eventTime: nothing for a whole day, ~ when approximate, the caregiver's words for a part of the day", () => {
    assert.equal(BP.eventTime(water), "");
    assert.match(BP.eventTime({ ...water, time_certainty: "approx", occurred_start: "2026-09-29T20:00:00" }), /^~8:00\sPM$/);
    assert.match(BP.eventTime({ ...water, time_certainty: "exact", occurred_start: "2026-09-29T20:05:00" }), /^8:05\sPM$/);
    assert.equal(BP.eventTime({ ...water, time_certainty: "part_of_day", time_text: "evening" }), "evening");
    assert.match(BP.eventTime({ ...water, time_certainty: "window", occurred_start: "2026-09-21T21:00:00",
      occurred_end: "2026-09-22T08:05:00" }), /^9:00\sPM \u2013 8:05\sAM$/);
  });
  test("evidenceLabel marks the note that disagrees; the note that started the record has none", () => {
    assert.equal(BP.evidenceLabel("conflict"), "disagrees");
    assert.equal(BP.evidenceLabel("new"), "");
  });
});

describe("saved records: stored values read as a caregiver would say them", () => {
  const facts = (event_type, attributes) => BP.eventFacts({ event_type, attributes, uncertain_fields: [] })
    .map((f) => `${f.label}: ${f.value}`);
  test("appetite: a fraction eaten is a percentage, meals are joined in words", () => {
    assert.deepEqual(facts("appetite", { meal: "breakfast+dinner", trend: "improved", fraction_eaten: 0.9 }),
      ["Meal: breakfast and dinner", "Trend: improved", "Ate: ~90%"]);
    assert.deepEqual(facts("appetite", { fraction_eaten: 0.25 }), ["Ate: ~25%"]);
  });
  test("weight: the reading carries its unit, the change shows lb and % together", () => {
    assert.deepEqual(facts("weight", { unit: "lb", value: 9.1, method: "home scale", change_lb: -0.5, change_pct: -5.2,
      compared_to: { value: 9.6, unit: "lb", date: "2026-09-21" } }),
      ["Weight: 9.1 lb", "Method: home scale", "Change: −0.5 lb (−5.2%)"]);
    assert.deepEqual(facts("weight", { change_lb: 0.3 }), ["Change: +0.3 lb"]);
  });
  test("units on volumes and durations", () => {
    assert.deepEqual(facts("fluid_therapy", { volume_ml: 100, duration_min: 15 }), ["Volume: 100 mL", "Duration: 15 min"]);
    assert.deepEqual(facts("fluid_therapy", { prescribed: true, given: false }), ["Prescribed: yes", "Given: no"]);
  });
  test("uncertain alternatives are formatted the same way", () => {
    const f = BP.eventFacts({ attributes: { fraction_eaten: 0.5, fraction_eaten_alternatives: [0.5, 1] },
      uncertain_fields: ["attributes.fraction_eaten"] });
    assert.equal(f[0].value, "~50% or ~100%");
  });
});

describe("newsTopic: the icon for a headline when the publisher has no logo", () => {
  test("events first, then the animal, then adoption and shelters, else news", () => {
    assert.equal(BP.newsTopic("Cat adoption event this Saturday at the MSPCA"), "calendar");
    assert.equal(BP.newsTopic("Dog up for adoption from Boston animal shelter - CBS News"), "dog");
    assert.equal(BP.newsTopic("Kittens rescued from a storm drain"), "cat");
    assert.equal(BP.newsTopic("Adoption fees waived all month"), "heart");
    assert.equal(BP.newsTopic("Humane society expands its Boston site"), "home");
    assert.equal(BP.newsTopic("City council approves new budget"), "news");
    assert.equal(BP.newsTopic(null), "news");
  });
  test("whole words only: 'catalog' is not a cat, 'dogma' is not a dog", () => {
    assert.equal(BP.newsTopic("Library catalog goes digital"), "news");
    assert.equal(BP.newsTopic("Old dogma challenged"), "news");
  });
});

describe("newsTags: at most three short tags per article", () => {
  const tags = (a) => BP.newsTags(a).map((t) => `${t.kind}:${t.label}`);
  test("category, pet relevance and the city for a local story", () => {
    assert.deepEqual(tags({ category: "health_research", geography: "local", geo_label: "Boston, MA", pet_match: true,
      relevance_label: "Relevant to chronic kidney disease" }), ["topic:Research", "topic:CKD relevant", "geo:Boston"]);
  });
  test("only recalls and health alerts are orange; state, national and international are kept", () => {
    assert.deepEqual(tags({ category: "recall", geography: "national", geo_label: "National" }), ["alert:Recall", "geo:National"]);
    assert.deepEqual(tags({ category: "public_health", geography: "state", geo_label: "Massachusetts" }),
      ["alert:Health alert", "geo:Massachusetts"]);
    assert.deepEqual(tags({ category: "policy", important: true, geography: "international", geo_label: "International" }),
      ["topic:Policy", "geo:International"]);
    assert.deepEqual(tags({ category: "community_event", geography: "local", geo_label: "Boston, MA" }), ["topic:Local event", "geo:Boston"]);
    assert.deepEqual(tags({ category: "adoption_shelter", geography: "local", geo_label: "Cambridge, MA" }), ["topic:Adoption", "geo:Cambridge"]);
    // a local story is tagged with the searched city, not the place the classifier named
    assert.deepEqual(BP.newsTags({ category: "adoption_shelter", geography: "local", geo_label: "Animal Rescue League of Boston" },
      "Boston, MA").map((t) => t.label), ["Adoption", "Boston"]);
  });
  test("no relevance tag without a pet match: an importance reason is not a relevance claim", () => {
    assert.deepEqual(tags({ category: "recall", important: true, relevance_label: "Recall of a cat food sold nationwide",
      geography: "national", geo_label: "National" }), ["alert:Recall", "geo:National"]);
    assert.deepEqual(tags({ category: "recall", pet_match: false, relevance_label: "Relevant to chronic kidney disease" }), ["alert:Recall"]);
  });
  test("generic pet news and an unknown place add nothing", () => {
    assert.deepEqual(tags({ category: "general_pet", category_label: "Pet news", geography: "unknown", geo_label: "" }), []);
    assert.deepEqual(tags({}), []);
  });
  test("condition names become short tags", () => {
    assert.equal(BP.conditionTag("chronic kidney disease"), "CKD relevant");
    assert.equal(BP.conditionTag("polycystic kidney disease"), "PKD relevant");
    assert.equal(BP.conditionTag("dental disease (periodontitis, tooth resorption)"), "Dental relevant");
    assert.equal(BP.conditionTag("chronic vomiting (suspected inflammatory bowel disease)"), "Digestive relevant");
    assert.equal(BP.conditionTag("hyperthyroidism"), "Hyperthyroid relevant");
    assert.equal(BP.conditionTag("feline asthma"), "Feline asthma relevant");
    assert.equal(BP.conditionTag(""), "");
  });
});

describe("nothingRecorded: a processed note with nothing to record is called out", () => {
  test("a done note without items", () => {
    assert.equal(BP.nothingRecorded({ status: "done", items: [] }), true);
    assert.equal(BP.nothingRecorded({ status: "done" }), true);
  });
  test("a saved item, a question, an answer or a held note is not", () => {
    assert.equal(BP.nothingRecorded({ status: "done", items: [{ decision: "new", event_id: "e1" }] }), false);
    assert.equal(BP.nothingRecorded({ status: "needs_clarification", items: [{ decision: "clarify" }] }), false);
    assert.equal(BP.nothingRecorded({ status: "query", answer: { text: "2 times" } }), false);
    assert.equal(BP.nothingRecorded({ status: "wrong_pet", items: [] }), false);
    assert.equal(BP.nothingRecorded(null), false);
  });
});

describe("featuredDemo: the three demo caregivers offered at sign-in and in Settings", () => {
  const users = ["u_ana", "u_bea", "u_dan", "u_kenji", "u_leo", "u_mia", "u_omar", "u_rita", "u_sam"]
    .map((id) => ({ user_id: id, display_name: id.slice(2) }));
  const ids = (list) => list.map((u) => u.user_id);
  test("Rita (owner), Dan (editor), Mia (viewer), in that order", () => {
    assert.deepEqual(ids(BP.featuredDemo(users)), ["u_rita", "u_dan", "u_mia"]);
  });
  test("a partial seed offers only the featured caregivers it has", () => {
    const partial = users.filter((u) => u.user_id !== "u_mia");
    assert.deepEqual(ids(BP.featuredDemo(partial)), ["u_rita", "u_dan"]);
  });
  test("a deployment without those three offers its first three; nothing for no users", () => {
    const other = [{ user_id: "u_x" }, { user_id: "u_y" }, { user_id: "u_z" }, { user_id: "u_w" }];
    assert.deepEqual(ids(BP.featuredDemo(other)), ["u_x", "u_y", "u_z"]);
    assert.deepEqual(BP.featuredDemo([]), []);
    assert.deepEqual(BP.featuredDemo(undefined), []);
  });
});

describe("report citations: numbered once per report, from the server's order", () => {
  const order = ["msg_b", "msg_a", "msg_c"];                       // report.py citation_order, sent as `citations`
  const nums = (html) => [...html.matchAll(/data-mid="(m[\w-]+)">(\d+)</g)].map((m) => `${m[1]}=${m[2]}`);
  test("adjacent markers become one bracket, in ascending order, each a link to its note", () => {
    const html = BP.numberCites("Clustered in December [msg_a][msg_b].", order);
    assert.equal(html.replace(/<[^>]+>/g, ""), "Clustered in December [1, 2].");
    assert.deepEqual(nums(html), ["msg_b=1", "msg_a=2"]);
  });
  test("a repeated note keeps its number and appears once in its bracket", () => {
    const html = BP.numberCites("x [msg_a][msg_a] y [msg_a]", order);
    assert.equal(html.replace(/<[^>]+>/g, ""), "x [2] y [2]");
  });
  test("an id the report does not carry is dropped, never numbered or shown", () => {
    const html = BP.numberCites("seen [msg_c] and [msg_zz][msg_yy]", order);
    assert.equal(html.replace(/<[^>]+>/g, ""), "seen [3] and ");
    assert.ok(!html.includes("msg_zz") && !html.includes("msg_yy"));
  });
  test("without the server's list, the same first-appearance rule gives the same numbers", () => {
    const md = "Summary [msg_b][msg_a].\n- Appetite [msg_c]\n- Vomiting [msg_a]";
    assert.deepEqual(BP.citeOrder(md), order);
  });
});

describe("records calendar: jumping to another month", () => {
  test("month lengths and leap years: the same day, or the month's last day", () => {
    assert.equal(BP.monthJump("2026-01-31", 2024, 1), "2024-02-29");                  // leap year
    assert.equal(BP.monthJump("2026-01-31", 2023, 1), "2023-02-28");
    assert.equal(BP.monthJump("2026-01-31", 2026, 3), "2026-04-30");
    assert.equal(BP.monthJump("2026-03-15", 2025, 11), "2025-12-15");                  // across a year
    assert.equal(BP.monthJump(null, 2026, 0), "2026-01-01");
    assert.equal(BP.daysInMonth(2000, 1), 29);                                           // divisible by 400
    assert.equal(BP.daysInMonth(1900, 1), 28);                                           // divisible by 100
  });
  test("the year picker pages through twelve years at a time", () => {
    assert.equal(BP.yearPageStart(2026), 2016);
    assert.equal(BP.yearPageStart(2028), 2028);
    assert.equal(BP.yearPageStart(2027), 2016);
  });
});

describe("visit report: the date range and saved report titles", () => {
  const max = "2026-12-15";
  test("a range is refused when a date is missing, it runs backwards or ends in the future", () => {
    assert.equal(BP.reportRangeError({ from: "", to: "2026-10-01", max }), "Pick both a start and an end date.");
    assert.equal(BP.reportRangeError({ from: "2026-10-02", to: "2026-10-01", max }), "The start date must be on or before the end date.");
    assert.equal(BP.reportRangeError({ from: "2026-12-01", to: "2026-12-16", max }), "The end date cannot be in the future.");
  });
  test("a single day and an ordinary range are fine", () => {
    assert.equal(BP.reportRangeError({ from: "2026-10-01", to: "2026-10-01", max }), "");
    assert.equal(BP.reportRangeError({ from: "2025-12-20", to: "2026-01-05", max }), "");
  });
  test("a saved report is titled by its period", () => {
    assert.equal(BP.reportPeriodLabel("2026-09-21", "2026-10-01"), "Sep 21 – Oct 1, 2026");
    assert.equal(BP.reportPeriodLabel("2025-12-20", "2026-01-05"), "Dec 20, 2025 – Jan 5, 2026");
    assert.equal(BP.reportPeriodLabel("2026-10-01", "2026-10-01"), "Oct 1, 2026");
    assert.equal(BP.reportPeriodLabel("2026-09-21T00:00:00", "2026-10-01"), "Sep 21 – Oct 1, 2026");
    assert.equal(BP.reportPeriodLabel("nope", "2026-10-01"), "");
  });
});

describe("pet form: sex and reproductive status are two controls, one stored text", () => {
  test("the values the app has always stored are read back into both controls", () => {
    assert.deepEqual(BP.parseSex("female (spayed)"), { sex: "female", fixed: "yes" });
    assert.deepEqual(BP.parseSex("female (intact)"), { sex: "female", fixed: "no" });
    assert.deepEqual(BP.parseSex("male (neutered)"), { sex: "male", fixed: "yes" });
    assert.deepEqual(BP.parseSex("male (intact)"), { sex: "male", fixed: "no" });
    assert.deepEqual(BP.parseSex(null), { sex: "unknown", fixed: "unknown" });
  });
  test("older or hand-written values are read as well as possible", () => {
    assert.deepEqual(BP.parseSex("FS"), { sex: "female", fixed: "yes" });
    assert.deepEqual(BP.parseSex("Male, neutered"), { sex: "male", fixed: "yes" });
    assert.deepEqual(BP.parseSex("not spayed female"), { sex: "female", fixed: "no" });
    assert.deepEqual(BP.parseSex("Female"), { sex: "female", fixed: "unknown" });
  });
  test("an unknown status is never written as intact", () => {
    assert.equal(BP.formatSex("female", "unknown"), "female");
    assert.equal(BP.formatSex("male", "unknown"), "male");
    assert.equal(BP.formatSex("unknown", "yes"), "spayed or neutered");
    assert.equal(BP.formatSex("unknown", "no"), "intact");
    assert.equal(BP.formatSex("unknown", "unknown"), null);
    for (const sex of ["female", "male", "unknown"]) for (const fixed of ["yes", "no", "unknown"]) {
      const v = BP.formatSex(sex, fixed);
      if (v) assert.deepEqual(BP.parseSex(v), { sex, fixed }, v);            // every combination reads back the same
    }
  });
  test("the second control is labelled for the sex; Home shows the value capitalised", () => {
    assert.equal(BP.fixedLabel("female"), "Spayed");
    assert.equal(BP.fixedLabel("male"), "Neutered");
    assert.equal(BP.fixedLabel("unknown"), "Spayed or neutered");
    assert.equal(BP.sexLabel("female (spayed)"), "Female (spayed)");
  });
});

describe("pet form: diagnosed conditions and breed", () => {
  const names = (list) => list.map((o) => o.name);
  test("search finds full names and abbreviations, and leaves out what is already chosen", () => {
    assert.deepEqual(names(BP.searchOptions(BP.CONDITION_CATALOG, "CKD")), ["Chronic kidney disease"]);
    assert.equal(names(BP.searchOptions(BP.CONDITION_CATALOG, "fiv"))[0], "Feline immunodeficiency virus");
    assert.equal(names(BP.searchOptions(BP.CONDITION_CATALOG, "hcm"))[0], "Heart disease");
    assert.ok(names(BP.searchOptions(BP.CONDITION_CATALOG, "kidney")).includes("Polycystic kidney disease"));
    assert.ok(!names(BP.searchOptions(BP.CONDITION_CATALOG, "kidney", ["chronic kidney disease"])).includes("Chronic kidney disease"));
    assert.deepEqual(BP.searchOptions(BP.CONDITION_CATALOG, "zzz"), []);
  });
  test("choosing and removing several conditions; duplicates in any case are refused", () => {
    const list = [];
    assert.equal(BP.addChoice(list, BP.matchOption(BP.CONDITION_CATALOG, "CKD")), true);
    assert.equal(BP.addChoice(list, { name: "Diabetes mellitus" }), true);
    assert.equal(BP.addChoice(list, { name: "ckd" }), false);                         // the same condition by abbreviation
    assert.equal(BP.addChoice(list, { name: "DIABETES MELLITUS" }), false);
    assert.equal(BP.addChoice(list, { name: "Feline asthma" }), true);                // another name for Asthma ...
    assert.equal(BP.addChoice(list, { name: "asthma" }), false);                      // ... which is listed once
    assert.equal(BP.addChoice(list, { name: "  Seizures  " }), true);                 // custom, trimmed
    assert.equal(BP.addChoice(list, { name: "seizures" }), false);
    assert.equal(BP.addChoice(list, { name: "   " }), false);
    assert.deepEqual(BP.conditionPayload(list), ["FCKD", "Diabetes mellitus", "Asthma", "Seizures"]);
    list.splice(1, 1);
    assert.deepEqual(BP.conditionPayload(list), ["FCKD", "Asthma", "Seizures"]);
    assert.deepEqual(BP.conditionPayload([]), []);
  });
  test("a pet's stored conditions keep their pack and custom entries when edited", () => {
    const chosen = BP.conditionChoices([{ code: "FIBD", name: "chronic vomiting (suspected inflammatory bowel disease)", stage_note: "x" },
      { code: "FDEN", name: "dental disease" }, { name: "Seizures" }, { name: "diabetes" }]);
    assert.deepEqual(chosen.map((c) => c.name), ["Inflammatory bowel disease", "Dental disease", "Seizures", "Diabetes mellitus"]);
    assert.deepEqual(BP.conditionPayload(chosen), ["FIBD", "FDEN", "Seizures", "Diabetes mellitus"]);
    assert.deepEqual(BP.conditionChoices(null), []);
  });
  test("breeds: common names and abbreviations; anything else is typed", () => {
    assert.deepEqual(names(BP.searchOptions(BP.BREED_CATALOG, "dsh")), ["Domestic shorthair"]);
    assert.equal(BP.matchOption(BP.BREED_CATALOG, "maine coon").name, "Maine Coon");
    assert.equal(BP.matchOption(BP.BREED_CATALOG, "DLH").name, "Domestic longhair");
    for (const b of ["Domestic mediumhair", "Mixed breed", "Unknown breed"]) assert.ok(BP.matchOption(BP.BREED_CATALOG, b));
    assert.equal(BP.matchOption(BP.BREED_CATALOG, "Tuxedo"), null);
  });
});

describe("group discussion: time separators and message groups", () => {
  const tz = "America/New_York";
  const now = new Date("2026-12-15T20:00:00Z");                       // Dec 15, 3:00 PM in New York
  test("today, yesterday, earlier this year and earlier years, in the reader's time zone", () => {
    assert.equal(BP.chatStamp("2026-12-15T15:35:00Z", now, tz), "10:35 AM");
    assert.equal(BP.chatStamp("2026-12-14T15:35:00Z", now, tz), "Yesterday, 10:35 AM");
    assert.equal(BP.chatStamp("2026-12-12T15:35:00Z", now, tz), "December 12, 10:35 AM");
    assert.equal(BP.chatStamp("2025-12-12T15:35:00Z", now, tz), "December 12, 2025, 10:35 AM");
    // 03:30 UTC on the 15th is still the 14th in New York, but already the 15th in Tokyo
    assert.equal(BP.chatStamp("2026-12-15T03:30:00Z", now, tz), "Yesterday, 10:30 PM");
    assert.equal(BP.chatStamp("2026-12-15T03:30:00Z", now, "Asia/Tokyo"), "Yesterday, 12:30 PM");
    // yesterday across a year boundary
    assert.equal(BP.chatStamp("2025-12-31T17:00:00Z", new Date("2026-01-01T17:00:00Z"), tz), "Yesterday, 12:00 PM");
    assert.equal(BP.chatStamp("nope", now, tz), "");
    assert.equal(BP.chatFullTime("2026-12-15T15:35:00Z", tz), "Tuesday, December 15, 2026 at 10:35 AM");
  });

  const msg = (id, author_id, author, created_at) => ({ id, author_id, author, body: `m${id}`, created_at });
  const shape = (items) => items.map((x) => x.kind === "stamp" ? `[${x.label}]`
    : `${x.m.id}${x.mine ? "me" : ""}${x.first ? "^" : ""}${x.last ? "$" : ""}`);
  test("a separator before the first message, after five quiet minutes and on a new day", () => {
    const ms = [msg(1, "u_a", "Ann", "2026-12-15T15:00:00Z"), msg(2, "u_a", "Ann", "2026-12-15T15:05:00Z"),   // exactly 5 min: same group
      msg(3, "u_a", "Ann", "2026-12-15T15:10:01Z"),                                                             // just over 5 min
      msg(4, "u_b", "Ben", "2026-12-15T15:11:00Z")];
    assert.deepEqual(shape(BP.chatLayout(ms, "u_me", now, tz)), ["[10:00 AM]", "1^", "2$", "[10:10 AM]", "3^$", "4^$"]);
    const days = [msg(1, "u_a", "Ann", "2026-12-15T04:58:00Z"), msg(2, "u_a", "Ann", "2026-12-15T05:01:00Z")];  // 11:58 PM, 12:01 AM
    assert.deepEqual(shape(BP.chatLayout(days, "u_me", now, tz)), ["[Yesterday, 11:58 PM]", "1^$", "[12:01 AM]", "2^$"]);
    assert.deepEqual(shape(BP.chatLayout(days, "u_me", now, "UTC")), ["[4:58 AM]", "1^", "2$"]);           // one day in UTC
  });
  test("ownership comes from the user id, not the display name", () => {
    const ms = [msg(1, "u_me", "Rita", "2026-12-15T15:00:00Z"), msg(2, "u_other", "Rita", "2026-12-15T15:01:00Z"),
      msg(3, null, "Rita", "2026-12-15T15:02:00Z"), msg(4, "u_me", "Rita R.", "2026-12-15T15:03:00Z"),
      msg(5, "u_me", "Rita R.", "2026-12-15T15:03:30Z")];
    assert.deepEqual(shape(BP.chatLayout(ms, "u_me", now, tz)), ["[10:00 AM]", "1me^$", "2^$", "3^$", "4me^", "5me$"]);
    assert.ok(BP.chatLayout(ms, null, now, tz).every((x) => !x.mine));                // signed out: nothing is mine
    assert.deepEqual(BP.chatLayout([], "u_me", now, tz), []);
  });
});
