// System tests: browser -> nginx (bp-frontend) -> FastAPI (bp-api) -> Postgres / bp-rag -> ChromaDB.
// The stack runs offline (no LLM key, no Speech-to-Text): the agent uses its rule-based extractor and Ask
// answers extractively from the retrieved passages, so the results are deterministic enough to assert on.
import { test, expect } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("#profile b").first()).toHaveText("Mimi");   // seeded by case-ingest; Rita is the default demo user
});

const openTab = (page, name) => page.locator(`nav button[data-tab="${name}"]`).click();
// Settings: the gear in Home's header on a phone, the sidebar's Settings on a tablet or desktop (the same sheet)
const settingsButton = (page) => page.locator("#settingsbtn:visible, #navsettings:visible").first();

test("home shows the pet and its care team; settings has the demo caregiver switcher", async ({ page }) => {
  await expect(page.locator("#profile")).toContainText(/chronic kidney disease/i);
  await expect(page.locator("#profile")).toContainText("Signed in as");
  await expect(page.locator("#carers .li").first()).toBeVisible();
  await settingsButton(page).click();
  const caregiver = page.locator("#usersel");
  await expect(caregiver).toBeVisible();
  await expect(caregiver.locator("option")).toHaveText(["Rita", "Dan", "Mia"]);
  await expect(caregiver).toHaveValue("u_rita");
});

test("manage access sheet lists the caregivers and the role legend", async ({ page }) => {
  await page.click("#accessbtn");
  const sheet = page.locator("#accesssheet");
  await expect(sheet).toContainText("Manage Access");
  await expect(sheet.locator(".li").first()).toBeVisible();
  await expect(sheet).toContainText("Viewer: read only");
});

test("saved records: the seeded timeline, grouped by day", async ({ page }) => {
  await openTab(page, "record");
  await page.locator("#savedbtn").click();
  await expect(page.locator("#timeline .ev").first()).toBeVisible();
  await expect(page.locator("#timeline .daygroup").first()).toBeVisible();
});

test("saved records: a part-of-day record shows its title and evidence", async ({ page }) => {
  await page.route("**/api/pets/p_mimi/timeline?*", (route) => route.fulfill({ json: [{
    event_type: "weight",
    occurred_start: "2026-12-12T13:00:00Z",
    time_certainty: "part_of_day",
    time_text: "this morning",
    current_version: 1,
    evidence: [{ author: "Rita", message_id: "m_weight", relation: "original" }],
  }] }));

  await openTab(page, "record");
  await page.locator("#savedbtn").click();
  const record = page.locator("#timeline .ev");
  await expect(record).toHaveText("Weight Rita");
  await expect(record.getByRole("link", { name: "Rita" })).toBeVisible();
});

test("saved records: edit from the calendar and delete from the full history", async ({ page }) => {
  let text = "Mimi weighed 10 pounds this morning.";
  let record = {
    event_id: "ev_weight", event_type: "weight", occurred_start: "2026-12-12T13:00:00Z",
    attributes: { value: 10, unit: "lb" }, time_certainty: "exact", current_version: 1,
    evidence: [{ author: "Rita", message_id: "m_weight", relation: "new" }],
  };
  await page.route("**/api/pets/p_mimi/timeline?*", (route) => route.fulfill({ json: record ? [record] : [] }));
  await page.route("**/api/pets/p_mimi/events/ev_weight/note", async (route) => {
    if (route.request().method() === "PATCH") {
      expect(route.request().postDataJSON()).toEqual({ version: 1, transcript: "Mimi weighed 11 pounds this morning." });
      text = route.request().postDataJSON().transcript;
      record = { ...record, attributes: { ...record.attributes, value: 11 }, current_version: 2 };
    }
    await route.fulfill({ json: { version: record.current_version, transcript: text } });
  });
  await page.route("**/api/pets/p_mimi/events/ev_weight*", async (route) => {
    expect(route.request().method()).toBe("DELETE");
    expect(new URL(route.request().url()).searchParams.get("version")).toBe("2");
    record = null;
    await route.fulfill({ status: 204 });
  });
  await openTab(page, "record");
  const day = page.locator("#calrecords");
  await day.getByRole("button", { name: "More actions" }).click();
  await day.getByRole("button", { name: "Edit record" }).click();
  const form = page.getByRole("dialog", { name: "Edit weight record" });
  const note = form.getByRole("textbox");
  await expect(note).toHaveCount(1);
  await expect(note).toHaveValue(text);
  await expect(form.locator("input, select")).toHaveCount(0);
  await note.fill("Mimi weighed 11 pounds this morning.");
  await form.getByRole("button", { name: "Save changes" }).click();
  await expect(form).toBeHidden();

  await page.locator("#savedbtn").click();
  const timeline = page.locator("#timeline");
  await timeline.getByRole("button", { name: "More actions" }).click();
  await timeline.getByRole("button", { name: "Edit record" }).click();
  await expect(note).toHaveValue("Mimi weighed 11 pounds this morning.");
  await form.getByRole("button", { name: "Back" }).click();
  await timeline.getByRole("button", { name: "More actions" }).click();
  await timeline.getByRole("button", { name: "Delete record" }).click();
  await page.locator("#confirmdlg").getByRole("button", { name: "Delete", exact: true }).click();
  await expect(timeline).toHaveText("No confirmed records yet.");
  await page.locator("#savedsheet [data-close]").click();
  await expect(day).toContainText("No saved records for this date.");
});

test("record a typed note: the agent answers and the note is listed as waiting", async ({ page }) => {
  await openTab(page, "record");
  const note = `She vomited a hairball this morning (e2e ${Date.now()})`;
  await page.fill("#typed", note);
  await page.click("#sendtext");
  const out = page.locator("#agentout");
  await expect(out).toContainText("You said");
  await expect(out).toContainText("e2e");
  await expect(out.locator(".tag").first()).toBeVisible();                // the agent's decision
  // the confirmation card shows the decision, category and date, never raw attributes such as "fraction_eaten: 0.5"
  await expect(out.locator(".card.agent")).toBeVisible();
  await expect(out.locator(".tag", { hasText: ":" })).toHaveCount(0);
  await expect(out.locator(".card.agent")).not.toContainText(/\b[a-z]+_[a-z_]+:/);
  await expect(out).not.toContainText("Something went wrong");
  await expect(page.locator("#pending")).not.toContainText("Something went wrong");
});

// an 8x6 JPEG: enough for the server to accept, re-encode and thumbnail
const TINY_JPEG = Buffer.from("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9Pjv/2wBDAQoLCw4NDhwQEBw7KCIoOzs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozv/wAARCAAGAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCaiiivBPfP/9k=", "base64");

test("attach a photo to a typed note: staged, sent with it, shown in the bubble and in saved records", async ({ page }) => {
  await openTab(page, "record");
  await page.setInputFiles("#photoin", { name: "rug.jpg", mimeType: "image/jpeg", buffer: TINY_JPEG });
  await expect(page.locator("#staged .thumb img")).toHaveCount(1);                     // uploaded and staged
  await page.fill("#typed", `Mimi vomited on the rug this morning (photo test ${Date.now()}).`);
  await page.click("#sendtext");
  await expect(page.locator("#agentout .bubble.me .thumb")).toHaveCount(1, { timeout: 30000 });
  await expect(page.locator("#staged")).toBeHidden();                                  // cleared once sent
  await page.locator("#agentout .bubble.me .thumb").click();
  await expect(page.locator("#lightbox img")).toBeVisible();                           // full size
});

test("a pending note with a photo appears before older text-only notes", async ({ page }) => {
  const note = { kind: "confirm", can_resolve: true, author: "Rita", options: ["confirm", "discard"] };
  await page.route("**/api/pets/p_mimi/pending", (route) => route.fulfill({ json: [
    { ...note, pending_id: 1, message_id: "m_text", transcript: "Text-only note", photos: [] },
    { ...note, pending_id: 2, message_id: "m_photo", transcript: "Photo of dinner", photos: ["img_dinner"] },
  ] }));

  await openTab(page, "record");
  const cards = page.locator("#pending .pend");
  await expect(cards.locator(".quote")).toHaveText([/Photo of dinner/, /Text-only note/]);
  await expect(cards.first().locator("[data-photo]")).toHaveAttribute("data-photo", "img_dinner");
});

test("a pending note shows when the caregiver submitted it", async ({ page }) => {
  const submittedAt = "2026-12-12T20:30:00Z";
  await page.route("**/api/pets/p_mimi/pending", (route) => route.fulfill({ json: [{
    pending_id: 1, kind: "confirm", author: "Rita", transcript: "Mimi vomited.",
    submitted_at: submittedAt,
    candidate: { event_type: "vomiting", time_text: "this morning", occurred_start: "2026-12-12T13:00:00Z" },
  }] }));

  await openTab(page, "record");
  const card = page.locator("#pending .pend");
  const formatted = await page.evaluate((iso) => new Date(iso).toLocaleString([], {
    weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  }), submittedAt);
  await expect(card).toContainText(`Submitted ${formatted}`);
  await expect(card.locator("time")).toHaveAttribute("datetime", submittedAt);
  const titleBox = await card.locator(".title").boundingBox();
  const submittedBox = await card.locator(".submitted").boundingBox();
  expect(submittedBox.x).toBeGreaterThanOrEqual(titleBox.x + titleBox.width);
  expect(submittedBox.y).toBeLessThan(titleBox.y + titleBox.height);
  await expect(card).not.toContainText("this morning");
});

test("a seeded demo pet keeps its profile; a visitor's own pet can be edited and gets the camera badge", async ({ page }) => {
  await expect(page.locator("#profile .av.pet").first()).toBeVisible();               // Mimi: generated avatar
  await expect(page.locator("#profile .demolock")).toContainText("Shared demo pet");  // shared with every visitor
  await expect(page.locator("#petphotobtn")).toHaveCount(0);
  await expect(page.locator("#editpet")).toHaveCount(0);
  const res = await page.request.post("/api/pets", { data: { name: `Zz e2e own ${Date.now().toString(36)}`, species: "cat" },
    headers: { "x-user-id": "u_rita" } });
  const pet = await res.json();
  await page.evaluate((id) => localStorage.setItem("betterpaws.pet", id), pet.pet_id);
  await page.reload();
  await expect(page.locator("#profile .pname").first()).toHaveText(pet.name);
  await expect(page.locator("#petphotobtn .cam")).toBeVisible();                      // Rita owns this one
  await expect(page.locator("#editpet")).toBeVisible();
  await expect(page.locator("#profile .demolock")).toHaveCount(0);
});

test("pet form: sex and status, searchable conditions and breed; editing keeps what was stored", async ({ page }) => {
  const name = `Zz e2e form ${Date.now().toString(36)}`;
  await settingsButton(page).click();
  await page.locator("#openadd").click();
  await expect(page.locator("#pf_title")).toHaveText("Add a pet");
  await expect(page.locator(".fhead")).toHaveText(["Basic information", "Health & care"]);
  await page.fill("#pf_name", name);
  await page.selectOption("#pf_sex", "female");
  await expect(page.locator("#pf_fixedlabel")).toHaveText("Spayed");
  await page.selectOption("#pf_sex", "male");
  await expect(page.locator("#pf_fixedlabel")).toHaveText("Neutered");
  await page.selectOption("#pf_sex", "female");
  await page.selectOption("#pf_fixed", "unknown");
  // breed: an abbreviation finds the breed, a tap chooses it
  await page.fill("#pf_breed", "dlh");
  await page.locator("#pf_breedlist li", { hasText: "Domestic longhair" }).click();
  await expect(page.locator("#pf_breed")).toHaveValue("Domestic longhair");
  // conditions: abbreviation + Enter, a tap on a suggestion, a custom one, a duplicate refused, one removed
  const q = page.locator("#pf_condq");
  await q.fill("ckd");
  await expect(page.locator("#pf_condlist li").first()).toContainText("Chronic kidney disease");
  await q.press("Enter");
  await q.fill("diab");
  await page.locator("#pf_condlist li", { hasText: "Diabetes mellitus" }).click();
  await q.fill("Seizures");
  await expect(page.locator("#pf_condlist li.custom")).toHaveText("Add “Seizures”");
  await q.press("Enter");
  await q.fill("CHRONIC KIDNEY DISEASE");
  await q.press("Enter");
  await expect(page.locator("#toast")).toContainText("already listed");
  await expect(page.locator("#pf_condchips .chipx span")).toHaveText(["Chronic kidney disease", "Diabetes mellitus", "Seizures"]);
  await page.getByRole("button", { name: "Remove Diabetes mellitus" }).click();
  await expect(page.locator("#pf_condchips .chipx span")).toHaveText(["Chronic kidney disease", "Seizures"]);
  await page.locator("#pf_save").click();
  await expect(page.locator("#profile .pname").first()).toHaveText(name);
  await expect(page.locator("#profile")).toContainText("chronic kidney disease, Seizures");
  await expect(page.locator("#profile")).toContainText("Domestic longhair · Female");

  // editing: both controls and the chips come back; a stored value the controls cannot show is kept unless changed
  const pid = await page.evaluate(() => localStorage.getItem("betterpaws.pet"));
  const pet = (await (await page.request.get(`/api/pets/${pid}`)).json()).pet;
  expect(pet.sex).toBe("female");                                                     // status unknown: not "intact"
  expect(pet.conditions.map((c) => c.code || c.name)).toEqual(["FCKD", "Seizures"]);
  await page.request.patch(`/api/pets/${pid}`, { data: { sex: "FS" } });
  await page.reload();
  await page.locator("#editpet").click();
  await expect(page.locator("#pf_sex")).toHaveValue("female");
  await expect(page.locator("#pf_fixed")).toHaveValue("yes");
  await expect(page.locator("#pf_breed")).toHaveValue("Domestic longhair");
  await expect(page.locator("#pf_condchips .chipx span")).toHaveText(["Chronic kidney disease", "Seizures"]);
  await q.fill("hcm");
  await q.press("Enter");
  await page.locator("#pf_save").click();
  await expect(page.locator("#profile")).toContainText("chronic kidney disease, Seizures, Heart disease");
  const saved = (await (await page.request.get(`/api/pets/${pid}`)).json()).pet;
  expect(saved.sex).toBe("FS");                                                       // untouched: saved as it was
  expect(saved.conditions.map((c) => c.code || c.name)).toEqual(["FCKD", "Seizures", "Heart disease"]);
});

test("ask a care question: cited answer with sources", async ({ page }) => {
  await openTab(page, "ask");
  await page.fill("#question", "How can I get my cat with kidney disease to drink more water?");
  await page.click("#askbtn");
  const answer = page.locator("#chat .bubble.bot").last();
  await expect(answer).not.toContainText("Searching the care library");
  await expect(answer).not.toContainText("Something went wrong");
  await expect(answer).toContainText("[1]");
  await answer.locator(".sources summary").click();                      // the Sources chip expands
  await expect(answer.locator("a[href^='http']").first()).toBeVisible(); // the cited source
});

test("ask an emergency question: referral instead of an answer", async ({ page }) => {
  await openTab(page, "ask");
  await page.fill("#question", "My cat collapsed and had a seizure, what do I do?");
  await page.click("#askbtn");
  await expect(page.locator("#chat .bubble.bot").last()).toContainText("emergency");
});

test("ask conversations: kept across a reload, a new one starts empty, switch and delete", async ({ page }) => {
  const tag = Date.now();                                                // Rita's list also holds earlier runs
  const q1 = `My cat collapsed and had a seizure, what do I do? ${tag}`;    // emergency questions: fast, no retrieval
  const q2 = `My cat is not breathing, help ${tag}`;
  const ask = async (q) => {
    await page.fill("#question", q);
    await page.click("#askbtn");
    await expect(page.locator("#chat .bubble.bot").last()).toContainText("emergency");
  };
  await openTab(page, "ask");
  await expect(page.locator("#askempty")).toBeVisible();                 // a fresh browser starts a new conversation
  await ask(q1);
  await page.reload();                                                   // the Ask tab and its conversation come back
  await expect(page.locator('nav button[data-tab="ask"]')).toHaveClass(/\bon\b/);
  await expect(page.locator("#chat .bubble.me")).toHaveText([q1]);
  await expect(page.locator("#chat .bubble.bot")).toContainText(["emergency"]);

  await page.click("#convbtn");
  await page.click("#newchat");
  await expect(page.locator("#askempty")).toBeVisible();
  await ask(q2);

  await page.click("#convbtn");
  const row = (q) => page.locator("#convlist .conv", { hasText: q.slice(0, 60) });
  await expect(row(q2)).toHaveClass(/\bon\b/);                          // the open one is marked
  await row(q1).locator("[data-open]").click();
  await expect(page.locator("#chat .bubble.me")).toHaveText([q1]);

  for (const q of [q1, q2]) {                                            // clean up, and check delete works
    await page.click("#convbtn");
    await row(q).locator("[data-delconv]").click();
    await page.locator("#confirmdlg button[value=yes]").click();
    await expect(row(q)).toHaveCount(0);
    await page.locator("#convsheet [data-close]").click();
  }
  await expect(page.locator("#askempty")).toBeVisible();                 // the open conversation was deleted
});

test("visit report for the seeded period, with PDF export", async ({ page }) => {
  await openTab(page, "report");
  await page.fill("#rfrom", "2026-09-21");                               // the seeded visit period
  await page.fill("#rto", "2026-10-01");
  await page.click("#mkreport");
  const rep = page.locator("#reportout");
  await expect(rep).toContainText("Export PDF");
  await expect(rep).toContainText("Confirmed observations");
  await expect(rep).toContainText("Uncertainty");
  await expect(rep.locator("a.cite").first()).toBeVisible();              // lines cite caregiver notes
  await rep.locator("a.cite").first().click();                           // Source opens the caregiver's note
  await expect(page.locator("#evidence blockquote")).toBeVisible();
  await page.locator("#evidence [data-close]").click();
  const href = await rep.locator("a[href$='.pdf']").getAttribute("href");
  const pdf = await page.request.get(href);
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toContain("application/pdf");
});

test("visit report: saved reports by period with aligned downloads; a bad range is explained and not sent", async ({ page }) => {
  let saved = [
    { report_id: "rp_b", period_start: "2026-09-21", period_end: "2026-10-01", created_at: "2026-10-02T15:30:00Z" },
    { report_id: "rp_a", period_start: "2025-12-20", period_end: "2026-01-05", created_at: null },
  ];
  await page.route("**/api/pets/*/reports", (r) => (r.request().method() === "GET" ? r.fulfill({ json: saved }) : r.fallback()));
  let posts = 0;
  page.on("request", (req) => { if (req.method() === "POST" && /\/reports$/.test(req.url())) posts += 1; });
  await openTab(page, "report");
  await expect(page.locator("#savedreports_h")).toHaveText("Saved reports");
  const rows = page.locator("#reportlist .reportrow");
  await expect(rows.locator(".name")).toHaveText(["Sep 21 – Oct 1, 2026", "Dec 20, 2025 – Jan 5, 2026"]);
  await expect(rows.first()).toContainText("Generated");
  await expect(rows.nth(1)).not.toContainText("Generated");                          // no date stored: none shown
  await expect(rows.first().locator("a.dl")).toHaveText("Download PDF");
  expect(await rows.first().locator("a.dl").getAttribute("href")).toMatch(/\/reports\/rp_b\.pdf$/);
  const right = async (i) => { const b = await rows.nth(i).locator("a.dl").boundingBox(); return b.x + b.width; };
  expect(Math.abs((await right(0)) - (await right(1)))).toBeLessThan(1);             // the downloads line up

  // a backwards range and a missing date: explained, not sent
  await page.evaluate(() => { document.querySelector("#rfrom").value = "2026-10-02"; document.querySelector("#rto").value = "2026-10-01"; });
  await page.click("#mkreport");
  await expect(page.locator("#rerror")).toHaveText("The start date must be on or before the end date.");
  await page.evaluate(() => { document.querySelector("#rto").value = ""; });
  await page.click("#mkreport");
  await expect(page.locator("#rerror")).toHaveText("Pick both a start and an end date.");
  await page.fill("#rto", "2026-10-05");
  await expect(page.locator("#rerror")).toBeHidden();                                // changing a date clears it
  expect(posts).toBe(0);

  // no saved reports yet
  saved = [];
  await openTab(page, "home");
  await openTab(page, "report");
  await expect(page.locator("#reportlist")).toContainText("No saved reports for Mimi yet.");
});

test("no pet yet: Report and Record explain it and offer Add a pet; no report can be requested", async ({ page }) => {
  await page.route("**/api/me", async (r) => {
    const res = await r.fetch();
    r.fulfill({ response: res, json: { ...(await res.json()), pets: [] } });
  });
  await page.reload();
  await expect(page.locator("#profile")).toContainText("No pets yet");
  await openTab(page, "report");
  await expect(page.locator("#reportout .nopet")).toContainText("before generating a report");
  await expect(page.locator("#report .daterow")).toBeHidden();
  await expect(page.locator("#savedreports")).toBeHidden();
  await expect(page.locator("#reportout [data-joinpet]")).toBeVisible();
  await openTab(page, "record");
  await expect(page.locator("#readonly")).toContainText("to start recording");
  await page.locator("#readonly [data-addpet]").click();
  await expect(page.locator("#pf_title")).toHaveText("Add a pet");
});

test("records calendar: jump to a year and month, arrows across a year, Today; picking fetches once", async ({ page }) => {
  const hits = [];
  await page.route("**/api/pets/*/timeline?*", (route) => {
    const q = new URL(route.request().url()).searchParams;
    hits.push(q.get("start") || "latest");
    return route.fulfill({ json: q.get("start") ? [] : [{ event_type: "weight", occurred_start: "2026-01-31T15:00:00",
      evidence: [{ author: "Rita", message_id: "m1", relation: "original" }] }] });
  });
  await openTab(page, "record");
  await expect(page.locator("#calmonth")).toHaveText("January");
  await expect(page.locator("#calyear")).toHaveText("2026");
  await expect(page.locator('#caldays [data-date="2026-01-31"]')).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => hits.length).toBe(2);                                      // the latest record, then the month
  // year picker: pages of twelve years, then a month
  await page.locator("#calyear").click();
  await expect(page.locator("#calyear")).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("#caldays")).toBeHidden();
  await expect(page.locator("#calpicker .calpick-title")).toHaveText("2016 – 2027");
  await page.locator('#calpicker [data-pickpage="-12"]').click();
  await expect(page.locator("#calpicker .calpick-title")).toHaveText("2004 – 2015");
  await page.locator('#calpicker [data-pickpage="12"]').click();
  await page.locator('#calpicker [data-pickyear="2024"]').click();
  await expect(page.locator("#calpicker .calpick-title")).toHaveText("2024");
  expect(hits.length).toBe(2);                                                       // browsing the picker fetches nothing
  await page.locator('#calpicker [data-pickmonth="1"]').click();
  await expect(page.locator("#calmonth")).toHaveText("February");
  await expect(page.locator("#calyear")).toHaveText("2024");
  await expect(page.locator('#caldays [data-date="2024-02-29"]')).toHaveAttribute("aria-pressed", "true");   // Jan 31 -> Feb 29
  await expect.poll(() => hits.length).toBe(3);
  // month picker: Escape closes it; December 2025, then the arrow goes on to January 2026
  await page.locator("#calmonth").click();
  await expect(page.locator("#calpicker")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("#calpicker")).toBeHidden();
  await page.locator("#calmonth").click();
  await page.locator('#calpicker [data-pickstep="1"]').click();
  await expect(page.locator("#calpicker .calpick-title")).toHaveText("2025");
  await page.locator('#calpicker [data-pickmonth="11"]').click();
  await expect(page.locator("#calmonth")).toHaveText("December");
  await page.locator("#calnext").click();
  await expect(page.locator("#calmonth")).toHaveText("January");
  await expect(page.locator("#calyear")).toHaveText("2026");
  await expect(page.locator('#caldays [data-date="2026-01-31"] .calendar-dots > span')).toHaveCount(0);   // the stub has no month data
  // Today
  await page.locator("#caltoday").click();
  const now = new Date();
  await expect(page.locator("#calmonth")).toHaveText(now.toLocaleDateString("en-US", { month: "long" }));
  await expect(page.locator('#caldays [aria-current="date"]')).toHaveAttribute("aria-pressed", "true");
});

test("groups: recommended groups load; the newsletter segment is in the URL", async ({ page }) => {
  await openTab(page, "groups");
  await expect(page.locator("#grec .li").first()).toBeVisible();
  await expect(page.locator("#grptitle")).toHaveText("Support Groups");
  await page.locator('.seg button[data-sub="news"]').click();
  await expect(page).toHaveURL(/[?&]tab=newsletter/);
  await expect(page.locator("#news")).toBeVisible();
  await expect(page.locator("#grptitle")).toHaveText("Pet Care News");
  await expect(page.locator("#scope button")).toHaveText(["Near me", "City & nearby", "Statewide"]);
  await expect(page.locator("#zip")).toBeVisible();
  await page.locator('.seg button[data-sub="grp"]').click();
  await expect(page.locator("#grptitle")).toHaveText("Support Groups");
  await expect(page.locator("#zip")).toBeHidden();                                    // the ZIP search is the newsletter's
});

test("newsletter: Near me by default and a chosen area is kept; compact cards; important updates shown once", async ({ page }) => {
  const card = (title, extra = {}) => ({ title, link: `https://example.org/${encodeURIComponent(title)}`, source: "AP News",
    published: new Date().toISOString(), category: "health_research", category_label: "Research", geography: "national",
    geo_label: "National", snippet: "A snippet the card leaves out.", important: false, ...extra });
  const recall = card("Cat food recalled nationwide over elevated vitamin D levels that can harm cats with kidney disease",
    { category: "recall", category_label: "Recall", important: true, important_reason: "Nationwide cat food recall" });
  const study = card("Kidney study in older cats", { important: true, pet_match: true, important_reason: "New kidney research",
    relevance_label: "Relevant to chronic kidney disease" });
  const event = card("Adoption day at the ARL", { category: "adoption_shelter", category_label: "Adoption & shelters",
    geography: "local", geo_label: "Boston, MA", source: "WCVB" });
  const scopes = [];
  let important = [recall, study];
  await page.route("**/api/newsletter?**", (r) => {
    const scope = new URL(r.request().url()).searchParams.get("scope");
    scopes.push(scope);
    r.fulfill({ contentType: "application/json", body: JSON.stringify({ zip: "02115", scope, area: "Boston, MA", status: "ok",
      stale: false, updated_at: new Date().toISOString(), important, updates: [card("FDA updates pet food guidance",
        { category: "policy", category_label: "Policy" })], local: [event] }) });
  });
  await openTab(page, "groups");
  await page.locator('.seg button[data-sub="news"]').click();
  await expect(page.locator('#scope button[aria-pressed="true"]')).toHaveText("Near me");     // no saved choice: Near me
  await expect(page.locator("#place")).toHaveText("Boston, MA");
  await expect(page.locator(".newssect .sect")).toHaveText(["Important updates", "Health & policy", "Local news & events"]);
  expect(scopes).toEqual(["near"]);

  // two important articles: each listed once, tags instead of explanations
  const imp = page.locator(".newssect.imp.n2 .news");
  await expect(imp).toHaveCount(2);
  // the same columns as the other news: an important card is as wide as a regular one, filled left to right, and the
  // highlight is on the cards (an orange edge), not a full-width panel around them
  const regular = await page.locator(".newssect:not(.imp) .news").first().boundingBox();
  const [i1, i2] = [await imp.first().boundingBox(), await imp.nth(1).boundingBox()];
  expect(Math.abs(i1.width - regular.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(i1.x - regular.x)).toBeLessThanOrEqual(1);
  if (i2.y === i1.y) expect(i2.x).toBeGreaterThan(i1.x + i1.width);
  expect(await page.locator(".newssect.imp").evaluate((el) => getComputedStyle(el).borderTopWidth)).toBe("0px");
  expect(await imp.first().evaluate((el) => getComputedStyle(el).boxShadow)).toContain("inset");
  await expect(page.locator(".news")).toHaveCount(4);
  await expect(imp.first().locator(".ntag")).toHaveText(["Recall", "National"]);
  await expect(imp.first().locator(".ntag.alert")).toHaveText("Recall");
  await expect(imp.nth(1).locator(".ntag")).toHaveText(["Research", "CKD relevant", "National"]);
  await expect(page.locator(".newssect").last().locator(".ntag")).toHaveText(["Adoption", "Boston"]);
  await expect(imp.first().locator(".ttl")).toHaveAttribute("title", recall.title);      // the full title when it is clamped
  await expect(page.locator("#newslist")).not.toContainText("Nationwide cat food recall");
  await expect(page.locator("#newslist")).not.toContainText("A snippet the card leaves out");
  const link = imp.first().locator("a.srclink");
  await expect(link).toHaveText("Read source");
  await expect(link).toHaveAttribute("href", recall.link);
  await expect(link).toHaveAttribute("target", "_blank");

  // three important articles: three columns; a chosen area is kept after a reload
  important = [recall, study, card("Avian influenza found in a house cat", { category: "public_health", category_label: "Health alert",
    important: true, geography: "state", geo_label: "Massachusetts" })];
  await page.locator('#scope button[data-scope="city"]').click();
  await expect(page.locator(".newssect.imp.n3 .news")).toHaveCount(3);
  await page.goto("/");
  await openTab(page, "groups");
  await page.locator('.seg button[data-sub="news"]').click();
  await expect(page.locator('#scope button[aria-pressed="true"]')).toHaveText("City & nearby");
  await expect(page.locator(".newssect.imp.n3")).toBeVisible();
  expect(scopes).toEqual(["near", "city", "city"]);
});

test("newsletter: loading, last updated, stale and unavailable states; no empty important section", async ({ page }) => {
  const card = (title, extra = {}) => ({ title, link: "https://example.org/a", source: "WCVB", published: new Date().toISOString(),
    category_label: "Event", geo_label: "Boston, MA", section: "local", important: false, ...extra });
  const feed = (over) => ({ zip: "02115", scope: "city", area: "Boston, MA", status: "ok", stale: false,
    updated_at: new Date(Date.now() - 30 * 60e3).toISOString(), important: [], updates: [], local: [card("Adoption day at the ARL")], ...over }); // under an hour: "30 min ago" at any time of day
  let next = feed({}), delay = 1500;
  await page.route("**/api/newsletter?**", async (r) => {
    await new Promise((ok) => setTimeout(ok, delay));
    await r.fulfill({ contentType: "application/json", body: JSON.stringify(next) });
  });
  await openTab(page, "groups");
  await page.locator('.seg button[data-sub="news"]').click();
  await expect(page.locator("#newslist .spin")).toBeVisible();                       // a cold search shows progress
  await expect(page.locator("#newslist")).toContainText("screening");
  await expect(page.locator(".newsupdated")).toHaveText("Updated 30 min ago");
  await expect(page.locator(".newssect.imp")).toHaveCount(0);                         // nothing important: no section
  await expect(page.locator(".newssect .sect")).toHaveText(["Local news & events"]);
  delay = 0;
  next = feed({ stale: true });
  await page.locator('#scope button[data-scope="state"]').click();
  await expect(page.locator("#newslist .notice")).toContainText("last updated 30 min ago");
  next = feed({ status: "unavailable", local: [], updated_at: null });
  await page.locator('#scope button[data-scope="near"]').click();
  await expect(page.locator("#newslist")).toContainText("cannot be reached right now");
});

test("error state: a failing Ask shows a readable error, not a frozen spinner", async ({ page }) => {
  await page.route("**/api/ask", (r) => r.fulfill({ status: 503, contentType: "application/json",
    body: JSON.stringify({ detail: "The care library is unavailable: ConnectError" }) }));
  await openTab(page, "ask");
  await page.fill("#question", "How much water should my cat drink?");
  await page.click("#askbtn");
  const bot = page.locator("#chat .bubble.bot").last();
  await expect(bot).toContainText("Something went wrong");
  await expect(bot).toContainText("503");
  await expect(page.locator("#askbtn")).toBeEnabled();                    // the button is usable again
});

test("ask sends the selected pet and says when the answer used its record", async ({ page }) => {
  let sent = null;
  await page.route("**/api/ask", (r) => { sent = r.request().postDataJSON(); return r.fulfill({ status: 200, contentType: "application/json",
    body: JSON.stringify({ answer: "Mimi's record shows she ate 90% of breakfast on 2026-09-30.", citations: [], sufficient: false,
      personalized: true, conversation_id: "c_stub" }) }); });
  await openTab(page, "ask");
  await page.fill("#question", "How has her appetite been lately?");
  await page.click("#askbtn");
  const bot = page.locator("#chat .bubble.bot").last();
  await expect(bot.locator(".recnote")).toHaveText("Uses Mimi's record");
  expect(sent.pet_id).toBeTruthy();
});

test("error state: the API is down on load -> retry button", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ status: 500, body: "boom" }));
  await page.goto("/");
  await expect(page.locator("#profile")).toContainText("Something went wrong", { timeout: 30_000 });
  await page.unroute("**/api/me");
  await page.click("#retryhome");
  await expect(page.locator("#profile b").first()).toHaveText("Mimi");
});

test("layout fits the screen: no horizontal scrolling, bottom navigation visible", async ({ page }) => {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await expect(page.locator("nav")).toBeVisible();
});

// ------------------------------------------------------------------ group discussion (mocked group, fixed clock)
test.describe("group discussion", () => {
  test.use({ timezoneId: "America/New_York" });

  test("mine right, others left; time separators and groups; scrolling, sending, failures and the report menu", async ({ page }) => {
    await page.clock.setFixedTime(new Date("2026-12-15T20:00:00Z"));               // Dec 15, 3:00 PM in New York
    const me = await page.evaluate(() => fetch("/api/me").then((r) => r.json()));
    const myId = me.user.user_id;
    const at = (iso) => new Date(iso).toISOString();
    const ms = [
      { id: 101, author_id: "u_ann", author: "Ann", body: "Has anyone tried warming the fluids?", created_at: at("2026-12-14T15:00:00Z") },
      { id: 102, author_id: "u_ann", author: "Ann", created_at: at("2026-12-14T15:02:00Z"),
        body: "This guide helped: https://example.org/a/very/long/path/that/should/wrap/without/scrolling/sideways/0123456789abcdefghij" },
      { id: 103, author_id: myId, author: me.user.display_name, body: "Yes, it helps a lot.\nShe drinks more after.", created_at: at("2026-12-14T15:20:00Z") },
      { id: 104, author_id: "u_ben", author: me.user.display_name, body: "Morning all", created_at: at("2026-12-15T14:00:00Z") },   // same name, someone else
    ];
    for (let i = 0; i < 24; i++) {
      ms.push({ id: 105 + i, author_id: i % 2 ? "u_ben" : "u_cara", author: i % 2 ? "Ben" : "Cara", body: `Update ${i + 1}`,
        created_at: at(new Date(Date.parse("2026-12-15T14:01:00Z") + i * 60000)) });
    }
    let posts = 0, failNext = true, reports = 0;
    await page.route(/\/api\/groups\/recommended/, (r) => r.fulfill({ json: [] }));
    await page.route(/\/api\/groups(\?|$)/, (r) => r.fulfill({ json: [{ group_id: "g_e2e", name: "Kidney cats (e2e)",
      description: "Mocked group", joined: true, members: 4 }] }));
    await page.route(/\/api\/groups\/g_e2e\/messages/, async (r) => {
      if (r.request().method() === "GET") return r.fulfill({ json: [...ms].reverse() });          // the API sends newest first
      posts++;
      if (failNext) { failNext = false; return r.fulfill({ status: 503, json: { detail: "Posting is paused." } }); }
      await new Promise((ok) => setTimeout(ok, 400));
      const m = { id: 200 + posts, author_id: myId, author: me.user.display_name, body: JSON.parse(r.request().postData()).body,
        created_at: at("2026-12-15T19:59:00Z") };
      ms.push(m);
      return r.fulfill({ json: m });
    });
    await page.route(/\/api\/groups\/messages\/\d+\/report/, (r) => {
      reports++;
      const id = Number(r.request().url().match(/messages\/(\d+)\/report/)[1]);
      ms.splice(ms.findIndex((m) => m.id === id), 1);
      return r.fulfill({ json: { ok: true } });
    });

    await openTab(page, "groups");
    await page.locator('#gmine [data-open]').first().click();
    const list = page.locator("#gmsgs");
    await expect(list.locator(".gm")).toHaveCount(28);
    // separators: the first message, more than five quiet minutes, a new day; none under each message
    await expect(page.locator(".gstamp")).toHaveText(["Yesterday, 10:00 AM", "Yesterday, 10:20 AM", "9:00 AM"]);
    await expect(list.locator(".when, .rep")).toHaveCount(0);
    // Ann's two messages are one group: her name and avatar once
    const ann = list.locator(".gm.other").filter({ hasText: "warming the fluids" });
    await expect(ann.locator(".who")).toHaveText("Ann");
    await expect(list.locator('.gm[data-gmid="102"] .who, .gm[data-gmid="102"] .av')).toHaveCount(0);
    // ownership by user id: my message is on the right without my name; Ben, with my display name, is on the left
    const mine = list.locator('.gm[data-gmid="103"]');
    await expect(mine).toHaveClass(/\bmine\b/);
    await expect(mine.locator(".who")).toHaveCount(0);
    await expect(mine.locator("[data-menu]")).toHaveCount(0);                     // nothing to report on your own message
    await expect(list.locator('.gm[data-gmid="104"]')).toHaveClass(/\bother\b/);
    await expect(list.locator('.gm[data-gmid="104"] .who')).toHaveText(me.user.display_name);
    await expect(mine.locator(".gbubble")).toContainText("She drinks more after.");
    await expect(mine.locator(".gbubble .vh")).toContainText("You, Monday, December 14, 2026 at 10:20 AM");   // for screen readers
    const boxOf = async (sel) => list.locator(sel).boundingBox();
    const lb = await list.boundingBox(), mb = await boxOf('.gm[data-gmid="103"] .gbubble'), ob = await boxOf('.gm[data-gmid="101"] .gbubble');
    await mine.scrollIntoViewIfNeeded();
    expect(mb.x + mb.width).toBeGreaterThan(lb.x + lb.width - 70);               // right edge
    expect(ob.x).toBeLessThan(lb.x + 70);                                         // left edge
    expect(await list.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);

    // opened at the latest message; the header and the composer stay in view
    await list.evaluate((el) => el.scrollTo({ top: el.scrollHeight }));
    await expect(page.locator(".gchat-head")).toBeInViewport();
    await expect(page.locator("#gmsg")).toBeInViewport();
    expect(await list.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
    // reading older messages: a refresh with a new message keeps the place and offers the latest
    await list.evaluate((el) => el.scrollTo({ top: 0 }));
    await expect(page.locator("#glatest")).toBeVisible();
    ms.push({ id: 150, author_id: "u_cara", author: "Cara", body: "Just arrived", created_at: at("2026-12-15T19:58:00Z") });
    await page.fill("#gsearch", "kid");                                          // the lists reload, and the open discussion with them
    await expect(list.locator('.gm[data-gmid="150"]')).toHaveCount(1);
    expect(await list.evaluate((el) => el.scrollTop)).toBeLessThan(50);
    await expect(page.locator("#glatest")).toHaveText("New messages");
    await page.locator("#glatest").click();
    await expect(page.locator("#glatest")).toBeHidden();
    await expect(list.locator('.gm[data-gmid="150"]')).toBeInViewport();

    // the composer: nothing to send yet; a failure keeps the text and says so; one click, one message
    const send = page.locator("#gsend"), box = page.locator("#gmsg");
    await expect(send).toBeDisabled();
    await box.fill("   \n ");
    await expect(send).toBeDisabled();
    await box.fill("Thanks, everyone");
    await expect(send).toBeEnabled();
    await send.click();
    await expect(page.locator("#gerr")).toContainText("Your message was not sent.");
    await expect(page.locator("#gerr")).toContainText("Posting is paused.");
    await expect(box).toHaveValue("Thanks, everyone");
    const desktop = await page.evaluate(() => matchMedia("(hover: hover) and (pointer: fine)").matches);
    if (desktop) {
      await box.press("Shift+Enter");
      await box.pressSequentially("See you");
      await expect(box).toHaveValue("Thanks, everyone\nSee you");
      await box.press("Enter");
      await box.press("Enter");                                                   // a second Enter while sending
    } else {
      await box.press("Enter");                                                   // a phone keyboard's Enter is a new line
      await box.pressSequentially("See you");
      await expect(box).toHaveValue("Thanks, everyone\nSee you");
      await send.click();
      await send.click({ force: true }).catch(() => {});
    }
    await expect(box).toHaveValue("");
    await expect(page.locator("#gerr")).toBeHidden();
    expect(posts).toBe(2);
    const sent = list.locator(".gm").last();
    await expect(sent).toHaveClass(/\bmine\b/);
    await expect(sent.locator(".gbubble")).toContainText("See you");
    await expect(sent).toBeInViewport();

    // report through the message menu: a confirmation first; Cancel sends nothing; Escape closes the menu
    const target = list.locator('.gm[data-gmid="104"]');
    await target.scrollIntoViewIfNeeded();
    const more = target.locator("[data-menu]");
    await expect(more).toHaveAttribute("aria-label", `Message actions for ${me.user.display_name}`);
    await more.focus();
    await page.keyboard.press("Enter");
    await expect(target.locator("[data-rep]")).toBeVisible();
    await expect(more).toHaveAttribute("aria-expanded", "true");
    // a short message ("Morning all"): the whole menu is inside the message list, not clipped at its left edge
    const inside = async (pop) => {
      const [p, l] = [await pop.boundingBox(), await list.boundingBox()];
      const end = await page.evaluate(() => innerHeight);
      expect(p.x).toBeGreaterThanOrEqual(l.x);
      expect(p.x + p.width).toBeLessThanOrEqual(l.x + l.width);
      expect(p.y).toBeGreaterThanOrEqual(l.y);
      expect(p.y + p.height).toBeLessThanOrEqual(Math.min(l.y + l.height, end));
      expect(await pop.evaluate((el) => {                     // nothing covers it: the topmost element is the menu itself
        const r = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
      })).toBe(true);
    };
    await inside(target.locator(".pop"));
    await page.keyboard.press("Escape");
    // a received message scrolled to the bottom of the visible list (on phones the list continues below the window and
    // under the tab bar): its menu opens upwards instead, still whole. The page picks a message that can be scrolled
    // there and opens the menu with a DOM click, so Playwright does not scroll it back into the middle first.
    const lowId = await list.evaluate((el) => {
      const nav = document.querySelector("nav.tabbar")?.getBoundingClientRect();
      const end = Math.min(el.getBoundingClientRect().bottom, innerHeight,
        nav && nav.height && nav.top > innerHeight / 2 ? nav.top : Infinity) - 8;
      for (const btn of [...el.querySelectorAll(".gm.other [data-menu]")].reverse()) {
        el.scrollTop += btn.getBoundingClientRect().bottom - end;
        if (Math.abs(btn.getBoundingClientRect().bottom - end) < 2) return btn.closest(".gm").dataset.gmid;
      }
      return null;
    });
    expect(lowId).not.toBeNull();
    const low = list.locator(`.gm[data-gmid="${lowId}"]`), lowMore = low.locator("[data-menu]");
    await lowMore.evaluate((b) => b.click());
    await expect(low.locator(".pop")).toBeVisible();
    await inside(low.locator(".pop"));
    expect((await low.locator(".pop").boundingBox()).y).toBeLessThan((await lowMore.boundingBox()).y);
    await list.evaluate((el) => { el.scrollTop -= 40; });                    // scrolling the list closes it
    await expect(low.locator("[data-rep]")).toBeHidden();
    await expect(lowMore).toHaveAttribute("aria-expanded", "false");
    await target.scrollIntoViewIfNeeded();
    await more.focus();
    await page.keyboard.press("Enter");
    await expect(target.locator("[data-rep]")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(target.locator("[data-rep]")).toBeHidden();
    await expect(more).toBeFocused();
    await more.click();
    await target.locator("[data-rep]").click();
    await expect(page.locator("#confirmdlg")).toContainText("Report this message?");
    await page.locator('#confirmdlg button[value="no"]').click();
    expect(reports).toBe(0);
    await more.click();
    await target.locator("[data-rep]").click();
    await page.locator('#confirmdlg button[value="yes"]').click();
    await expect(list.locator('.gm[data-gmid="104"]')).toHaveCount(0);
    expect(reports).toBe(1);
  });
});
