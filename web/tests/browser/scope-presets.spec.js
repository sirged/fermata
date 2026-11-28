// Named drill scopes (#236). The scope in force is read from the drill
// section's data-* attributes; the session's preset through the API.
import { expect, test } from "@playwright/test";

import { forbiddenWord } from "../../src/lib/practice.js";
import { refuseUnlessThrowaway } from "./support/library.js";
import { resetTrainer } from "./support/trainer.js";

const drill = (page) => page.locator("section.drill");
const presets = (page) => page.locator(".presets");
const presetName = (page) => page.locator(".preset-name");
const savePreset = (page) => page.locator(".save-preset");

async function reset(request) {
  await resetTrainer(request);
  // Presets after the sessions, so cleanup doesn't rely on ON DELETE SET NULL.
  for (const preset of await (await request.get("/api/trainer/presets")).json()) {
    await request.delete(`/api/trainer/presets/${preset.id}`);
  }
}

test.beforeEach(async ({ page, request }) => {
  await refuseUnlessThrowaway(request, { because: "these tests delete practice history" });
  await reset(request);
});

/** Narrows the drill through its controls: a fret range, strings and a key. */
async function narrowScope(page, { startFret, endFret, keepStrings, keyRoot, keyQuality }) {
  await page.locator(".scope-start-fret").selectOption(String(startFret));
  await page.locator(".scope-end-fret").selectOption(String(endFret));
  const buttons = page.locator(".string-choice");
  const count = await buttons.count();
  for (let i = 0; i < count; i += 1) {
    const button = buttons.nth(i);
    const number = Number(await button.textContent());
    const selected = (await button.getAttribute("class")).includes("active");
    if (selected && !keepStrings.includes(number)) await button.click();
  }
  await page.locator(".key-enabled").check();
  await page.locator(".key-root").selectOption(keyRoot);
  await page.locator(".key-quality").selectOption(keyQuality);
}

/** Saves the scope under `name`, waits for the save, and returns the server's id. */
async function saveScopeAs(page, name) {
  const before = Number(await presets(page).getAttribute("data-preset-count"));
  await presetName(page).fill(name);
  await savePreset(page).click();
  await expect(presets(page)).toHaveAttribute("data-preset-count", String(before + 1));
  await expect(drill(page)).not.toHaveAttribute("data-preset", "");
  return Number(await drill(page).getAttribute("data-preset"));
}

const NARROW = {
  startFret: 5,
  endFret: 9,
  keepStrings: [1, 2],
  keyRoot: "G",
  keyQuality: "major",
};

async function expectScopeOnScreen(page, scope) {
  await expect(drill(page)).toHaveAttribute("data-start-fret", String(scope.startFret));
  await expect(drill(page)).toHaveAttribute("data-end-fret", String(scope.endFret));
  await expect(drill(page)).toHaveAttribute(
    "data-strings",
    [...scope.keepStrings].sort((a, b) => a - b).join(","),
  );
  await expect(drill(page)).toHaveAttribute(
    "data-key",
    `${scope.keyRoot} ${scope.keyQuality}`,
  );
}

// Saved here, offered there.

test("a scope saved in one drill is offered in the other, and picking it restores the strings, the fret range and the key", async ({
  page,
}) => {
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await narrowScope(page, NARROW);
  await expectScopeOnScreen(page, NARROW);

  await saveScopeAs(page, "Top two, fifth position");
  await expect(presets(page)).toHaveAttribute("data-preset-count", "1");
  // Saving also chooses it.
  await expect(page.locator(".preset-choice")).toHaveClass(/active/);

  // The other drill has its own state, loaded from the server.
  await page.goto("/#/chords");
  await expect(drill(page)).toBeVisible();
  await expect(presets(page)).toHaveAttribute("data-preset-count", "1");
  const choice = page.locator('.preset-choice[data-preset-name="Top two, fifth position"]');
  await expect(choice).toBeVisible();

  // On its defaults before the pick.
  await expect(drill(page)).toHaveAttribute("data-start-fret", "0");
  await expect(drill(page)).toHaveAttribute("data-key", "");

  await choice.click();
  await expectScopeOnScreen(page, NARROW);
  // The controls follow the state.
  await expect(page.locator(".key-enabled")).toBeChecked();
  await expect(page.locator(".key-root")).toHaveValue("G");
  await expect(page.locator(".scope-start-fret")).toHaveValue("5");
  await expect(page.locator(".string-choice.active")).toHaveCount(2);
});

test("turning a scope control by hand stops the drill claiming it is still on the saved scope", async ({
  page,
}) => {
  // A preset is in force only while the scope matches it; preset_id relies on that.
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await narrowScope(page, NARROW);
  await saveScopeAs(page, "Top two, fifth position");

  await page.locator(".scope-end-fret").selectOption("11");
  await expect(drill(page)).toHaveAttribute("data-preset", "");
  await expect(page.locator(".preset-choice.active")).toHaveCount(0);
});

// The practice row.

test("practice logged on a saved scope carries its id, and the note stops repeating what the id says", async ({
  page,
  request,
}) => {
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await narrowScope(page, NARROW);
  const presetId = await saveScopeAs(page, "Top two, fifth position");
  expect(presetId).toBeGreaterThan(0);

  await page.locator(".start-drill").click();
  const note = await drill(page).getAttribute("data-question-note");
  await page.locator(`.choice[data-note="${note}"]`).click();
  await expect(drill(page)).toHaveAttribute("data-asked", "1");
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const { sessions } = await (
    await request.get("/api/practice/sessions?limit=1000")
  ).json();
  expect(sessions.length).toBe(1);
  const [session] = sessions;
  expect(session.activity).toBe("fretboard");
  expect(session.preset_id).toBe(presetId);
  // The note keeps the counts but not the scope.
  expect(session.note).toContain("1 question");
  expect(session.note).not.toContain("frets");
  expect(session.note).not.toContain("key of");
  expect(forbiddenWord(session.note), session.note).toBeNull();
});

test("practice on a scope nobody named still says in words what it was narrowed to", async ({
  page,
  request,
}) => {
  // With no preset, the note is the only record of the scope.
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await narrowScope(page, NARROW);
  await expect(drill(page)).toHaveAttribute("data-preset", "");

  await page.locator(".start-drill").click();
  const note = await drill(page).getAttribute("data-question-note");
  await page.locator(`.choice[data-note="${note}"]`).click();
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const { sessions } = await (
    await request.get("/api/practice/sessions?limit=1000")
  ).json();
  expect(sessions.length).toBe(1);
  expect(sessions[0].preset_id).toBeNull();
  expect(sessions[0].note).toContain("frets 5-9");
  expect(sessions[0].note).toContain("key of G major");
});

// Removing one.

test("removing a saved scope leaves the practice logged under it, without the reference", async ({
  page,
  request,
}) => {
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await narrowScope(page, NARROW);
  const presetId = await saveScopeAs(page, "Top two, fifth position");

  await page.locator(".start-drill").click();
  const note = await drill(page).getAttribute("data-question-note");
  await page.locator(`.choice[data-note="${note}"]`).click();
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();

  const before = (await (await request.get("/api/practice/sessions?limit=1000")).json())
    .sessions[0];
  expect(before.preset_id).toBe(presetId);

  await page.locator(".delete-preset").click();
  await page.locator(".confirm-remove-yes").click();
  await expect(presets(page)).toHaveAttribute("data-preset-count", "0");
  await expect(drill(page)).toHaveAttribute("data-preset", "");
  expect(await (await request.get("/api/trainer/presets")).json()).toEqual([]);

  const after = (await (await request.get("/api/practice/sessions?limit=1000")).json())
    .sessions[0];
  expect(after.id).toBe(before.id);
  expect(after.seconds).toBe(before.seconds);
  expect(after.activity).toBe("fretboard");
  expect(after.preset_id).toBeNull();
});

test("removing a saved scope states how many sessions kept their time, and it drops out of the other drill's picker (#277)", async ({
  page,
  request,
}) => {
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await narrowScope(page, NARROW);
  await saveScopeAs(page, "Top two, fifth position");

  // One session under it, so the count below isn't zero.
  await page.locator(".start-drill").click();
  const note = await drill(page).getAttribute("data-question-note");
  await page.locator(`.choice[data-note="${note}"]`).click();
  await page.locator(".stop-drill").click();
  await expect(page.locator(".logged")).toBeVisible();
  expect(
    (await (await request.get("/api/practice/sessions?limit=1000")).json()).sessions.length,
  ).toBe(1);

  await page.locator(".delete-preset").click();
  await page.locator(".confirm-remove-yes").click();
  await expect(presets(page)).toHaveAttribute("data-preset-count", "0");
  const notice = page.locator(".preset-notice");
  await expect(notice).toBeVisible();
  const noticeText = await notice.textContent();
  expect(noticeText).toContain("1 session");
  expect(noticeText).toMatch(/kept their time/);
  expect(forbiddenWord(noticeText), noticeText).toBeNull();

  await page.goto("/#/chords");
  await expect(drill(page)).toBeVisible();
  await expect(presets(page)).toHaveAttribute("data-preset-count", "0");
  await expect(
    page.locator('.preset-choice[data-preset-name="Top two, fifth position"]'),
  ).toHaveCount(0);
});

test("a name already in use is refused in words rather than by making a second entry of it", async ({
  page,
}) => {
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await saveScopeAs(page, "Top two, fifth position");
  await expect(presets(page)).toHaveAttribute("data-preset-count", "1");

  await presetName(page).fill("Top two, fifth position");
  await savePreset(page).click();
  await expect(page.locator(".preset-problem")).toBeVisible();
  await expect(presets(page)).toHaveAttribute("data-preset-count", "1");
  const problem = await page.locator(".preset-problem").textContent();
  expect(forbiddenWord(problem), problem).toBeNull();
});

test("Remove asks first, and Keep leaves the saved scope where it was", async ({
  page,
  request,
}) => {
  await page.goto("/#/fretboard");
  await expect(drill(page)).toBeVisible();
  await saveScopeAs(page, "Open position");
  await expect(presets(page)).toHaveAttribute("data-preset-count", "1");

  await page.locator(".delete-preset").click();
  const confirm = page.locator(".confirm-remove");
  await expect(confirm).toContainText("Remove Open position?");
  const text = await confirm.textContent();
  expect(forbiddenWord(text), text).toBeNull();
  await page.locator(".confirm-remove-no").click();
  await expect(confirm).toHaveCount(0);
  await expect(presets(page)).toHaveAttribute("data-preset-count", "1");
  expect(await (await request.get("/api/trainer/presets")).json()).toHaveLength(1);
});

test("the picker's own words are held to the practice vocabulary, saved and unsaved alike", async ({
  page,
}) => {
  await page.goto("/#/chords");
  await expect(drill(page)).toBeVisible();
  const empty = await presets(page).innerText();
  expect(forbiddenWord(empty), empty).toBeNull();

  await saveScopeAs(page, "Open position");
  const filled = await presets(page).innerText();
  expect(forbiddenWord(filled), filled).toBeNull();
});
