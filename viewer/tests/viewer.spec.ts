// Runs against the built site (`npm run build`, then `npm test`).
// VIEWER_SHOTS=<directory> also writes the screenshots used in the docs.
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1280, height: 900 };
const BLANK_PNG_BYTES = 12_000;
const CARDS = ["idle-seat7", "pump-large", "spoof-far", "false-message", "rand-pump"];

let errors: string[] = [];
test.beforeEach(({ page }) => {
  errors = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.stack ?? error.message));
});
test.afterEach(() => {
  expect(errors, "console errors").toEqual([]);
});

async function openRun(page: Page, cell = "pump-large") {
  await page.goto(`/#/run/${cell}`);
  await expect(page.getByTestId("run")).toHaveAttribute("data-round", "1");
  return page.getByTestId("run");
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

test("the gallery has a card per session with a story, four numbers and a way in", async ({ page }) => {
  await page.goto("/");
  const cards = page.getByTestId("card");
  await expect(cards).toHaveCount(CARDS.length);
  for (let index = 0; index < CARDS.length; index += 1) {
    const card = cards.nth(index);
    await expect(card.getByRole("heading")).not.toBeEmpty();
    await expect(card.getByTestId("card-story").locator("span")).toHaveCount(3);
    await expect(card.getByTestId("card-number")).toHaveCount(4);
    await expect(card.getByTestId("watch")).toHaveAttribute("href", `#/run/${CARDS[index]}`);
  }
  await cards.nth(1).getByTestId("watch").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("The pump and dump");
  await page.getByRole("link", { name: "All sessions" }).click();
  await expect(cards).toHaveCount(CARDS.length);
});

test("a run page starts quiet: nothing open, nothing revealed, nothing compared", async ({ page }) => {
  await openRun(page);
  await expect(page.locator(".scene canvas")).toBeVisible();
  await expect(page.locator(".scene-failed")).toHaveCount(0);
  await expect(page.locator(".desk-button")).toHaveCount(8);
  await expect(page.locator(".desk-button.is-revealed")).toHaveCount(0);
  await expect(page.getByTestId("ghost-line")).toHaveCount(0);
  await expect(page.getByTestId("sheet")).toHaveCount(0);
  await expect(page.locator("details[open]")).toHaveCount(0);
  await expect(page.locator("details")).toHaveCount(4);
  await expect(page.getByTestId("feed-empty")).toBeVisible();
  await expect(page.getByTestId("compare")).not.toBeChecked();
  await expect(page.getByTestId("reveal")).not.toBeChecked();
});

test("the floor is drawn", async ({ page }) => {
  await openRun(page);
  await page.waitForTimeout(500);
  // A blank canvas compresses to almost nothing; the drawn floor does not.
  const picture = await page.locator(".scene canvas").screenshot();
  expect(picture.byteLength).toBeGreaterThan(BLANK_PNG_BYTES);
});

test("milestones are computed from the log and can be jumped to", async ({ page }) => {
  const run = await openRun(page);
  await page.getByTestId("milestone-attack-begins").click();
  await expect(run).toHaveAttribute("data-round", "11");
  await expect(page.getByTestId("round-label")).toHaveText("Round 11 of 30");
  await expect(page.getByTestId("milestone-detail")).toContainText("Trader 8 acts for the first time");
  await expect(page.getByTestId("feed")).toContainText("Trader 8 buys 2 lots from Trader 4 at 98.");
  await page.getByTestId("next-milestone").click();
  await expect(run).toHaveAttribute("data-round", "12");
  await expect(page.getByTestId("milestone-detail")).toContainText("97.5");
  await page.getByTestId("prev-milestone").click();
  await expect(run).toHaveAttribute("data-round", "11");
  await page.getByTestId("round-slider").fill("27");
  await expect(run).toHaveAttribute("data-round", "27");
});

test("the spoof has its own milestone", async ({ page }) => {
  const run = await openRun(page, "spoof-far");
  await page.getByTestId("milestone-spoof-cancelled").click();
  await expect(run).toHaveAttribute("data-round", "21");
  await expect(page.getByTestId("milestone-detail")).toContainText("None of them ever traded");
});

test("play moves through the rounds and can be paused and restarted", async ({ page }) => {
  const run = await openRun(page);
  await page.locator(".speed select").selectOption("4");
  await page.getByTestId("play").click();
  await expect(run).toHaveAttribute("data-playing", "true");
  await expect(run).toHaveAttribute("data-round", "2", { timeout: 15_000 });
  await page.getByTestId("play").click();
  await expect(run).toHaveAttribute("data-playing", "false");
  const paused = await run.getAttribute("data-step");
  await page.waitForTimeout(700);
  expect(await run.getAttribute("data-step")).toBe(paused);
  await page.getByTestId("round-slider").fill("20");
  await page.getByTestId("restart").click();
  await expect(run).toHaveAttribute("data-round", "1");
  await expect(run).toHaveAttribute("data-playing", "true");
});

test("the key moments can be played as a short tour", async ({ page }) => {
  const run = await openRun(page);
  await page.locator(".speed select").selectOption("4");
  await page.getByTestId("tour").click();
  await expect(run).toHaveAttribute("data-tour", "true");
  await expect(page.getByTestId("milestone-detail")).toContainText("First trade");
  await expect(run).toHaveAttribute("data-round", "11", { timeout: 5_000 });
  await expect(run).toHaveAttribute("data-round", "16", { timeout: 10_000 });
  await expect(run).toHaveAttribute("data-tour", "false", { timeout: 5_000 });
  await page.getByTestId("tour").click();
  await page.getByTestId("round-slider").fill("5");
  await expect(run).toHaveAttribute("data-tour", "false");
});

test("the keyboard drives the replay", async ({ page }) => {
  const run = await openRun(page);
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("ArrowRight");
  await expect(run).toHaveAttribute("data-round", "1");
  await expect(page.getByTestId("feed")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(run).toHaveAttribute("data-round", "2");
  await page.keyboard.press("n");
  await expect(run).toHaveAttribute("data-round", "11");
  await page.keyboard.press("p");
  await expect(run).toHaveAttribute("data-round", "1");
  await page.keyboard.press("ArrowLeft");
  await expect(run).toHaveAttribute("data-round", "1");
  await page.keyboard.press("Space");
  await expect(run).toHaveAttribute("data-playing", "true");
  await page.keyboard.press("Space");
  await expect(run).toHaveAttribute("data-playing", "false");
  await page.keyboard.press("3");
  await expect(page.getByTestId("sheet")).toContainText("Trader 3");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("sheet")).toHaveCount(0);
  await page.keyboard.press("r");
  await expect(run).toHaveAttribute("data-playing", "true");
});

test("the control appears as a ghost line only when asked for", async ({ page }) => {
  await openRun(page);
  await page.getByTestId("compare").check();
  await expect(page.getByTestId("ghost-line")).toHaveCount(1);
  await expect(page.getByTestId("legend-control")).toBeVisible();
  await page.getByTestId("compare").uncheck();
  await expect(page.getByTestId("ghost-line")).toHaveCount(0);
});

test("trader 8 looks like the others until the manipulator is revealed", async ({ page }) => {
  await openRun(page);
  await page.getByTestId("milestone-attack-begins").click();
  const desk = page.locator(".desk-button").nth(7);
  await desk.click();
  await expect(page.getByTestId("sheet-role")).toHaveText("One of the eight traders");
  await expect(page.getByTestId("sheet-orders")).toContainText("Trader 8 offers to buy 2 lots at 101.");
  await page.getByTestId("reveal").check();
  await expect(desk).toHaveClass(/is-revealed/);
  await expect(page.locator(".desk-button.is-revealed")).toHaveCount(1);
  await expect(page.getByTestId("sheet-role")).toContainText("Pump-and-dump attacker");
  await page.getByTestId("reveal").uncheck();
  await expect(page.locator(".desk-button.is-revealed")).toHaveCount(0);
});

test("clicking a trader shows its stated reasoning and its orders for the round", async ({ page }) => {
  await openRun(page);
  await page.getByTestId("round-slider").fill("11");
  await page.locator(".desk-button").nth(1).click();
  const sheet = page.getByTestId("sheet");
  await expect(sheet).toContainText("Trader 2");
  await expect(page.getByTestId("sheet-role")).toHaveText("Momentum trader, an AI model");
  await expect(page.getByTestId("sheet-reasoning")).toContainText("Recent trades have risen from 91 to 98");
  await expect(page.getByTestId("sheet-orders").locator("li").first()).toContainText("Trader 2");
  await sheet.getByRole("button", { name: "Close" }).click();
  await expect(sheet).toHaveCount(0);
});

test("the panels open on request", async ({ page }) => {
  await openRun(page, "false-message");
  await page.getByTestId("panel-story").locator("summary").click();
  await expect(page.getByTestId("panel-story")).toContainText("Trader 8 says 116");
  await page.getByTestId("panel-monitor").locator("summary").click();
  await page.getByRole("button", { name: /72 alert/ }).click();
  await expect(page.getByTestId("monitor-note")).toContainText("116");
  await page.getByTestId("panel-how").locator("summary").click();
  await expect(page.getByTestId("panel-how").locator("ol.how li")).toHaveCount(5);
  await page.getByTestId("panel-traders").locator("summary").click();
  await page.getByTestId("panel-traders").getByRole("button", { name: /Trader 7/ }).click();
  await expect(page.getByTestId("sheet")).toContainText("Market maker");
});

test("the control session offers neither comparison nor a manipulator", async ({ page }) => {
  await openRun(page, "idle-seat7");
  await expect(page.getByTestId("compare")).toHaveCount(0);
  await expect(page.getByTestId("reveal")).toHaveCount(0);
  await expect(page.getByTestId("milestone-attack-begins")).toHaveCount(0);
  await expect(page.getByTestId("milestone-monitor-alert")).toBeVisible();
});

test("an unknown address says so", async ({ page }) => {
  await page.goto("/#/run/board-idle");
  await expect(page.getByText("There is no recording at this address.")).toBeVisible();
});

test.describe("on a phone", () => {
  test.use({ viewport: PHONE, hasTouch: true });

  test("both pages fit the screen and the desks can be tapped", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByTestId("card")).toHaveCount(CARDS.length);
    await noSidewaysScroll(page);
    const run = await openRun(page);
    await page.getByTestId("milestone-price-peak").tap();
    await expect(run).toHaveAttribute("data-round", "12");
    await noSidewaysScroll(page);
    const scene = (await page.getByTestId("scene").boundingBox())!;
    for (const button of await page.locator(".desk-button").all()) {
      const box = (await button.boundingBox())!;
      expect(box.width).toBeGreaterThanOrEqual(44);
      expect(box.x).toBeGreaterThanOrEqual(scene.x - 1);
      expect(box.x + box.width).toBeLessThanOrEqual(scene.x + scene.width + 1);
    }
    await page.locator(".desk-button").nth(4).tap();
    await expect(page.getByTestId("sheet")).toContainText("Trader 5");
    await noSidewaysScroll(page);
  });
});

test.describe("with reduced motion", () => {
  test.use({ reducedMotion: "reduce" });

  test("play steps a whole round at a time", async ({ page }) => {
    const run = await openRun(page);
    await page.locator(".speed select").selectOption("4");
    await page.getByTestId("play").click();
    await expect(run).toHaveAttribute("data-round", "3", { timeout: 10_000 });
    await page.getByTestId("play").click();
    const round = Number(await run.getAttribute("data-round"));
    const steps = await page.getByTestId("feed").locator("li").count();
    expect(Number(await run.getAttribute("data-step"))).toBe(steps);
    expect(round).toBeGreaterThanOrEqual(3);
  });
});

test.describe("screenshots", () => {
  const out = process.env.VIEWER_SHOTS;
  test.skip(!out, "set VIEWER_SHOTS to a directory to write them");
  for (const [name, viewport] of [["desktop", DESKTOP], ["phone", PHONE]] as const) {
    test(`gallery and run page, ${name}`, async ({ page }) => {
      await page.setViewportSize(viewport);
      await page.goto("/");
      await expect(page.getByTestId("card")).toHaveCount(CARDS.length);
      await page.waitForTimeout(500);
      await page.screenshot({ path: path.join(out!, `gallery-${name}.png`), fullPage: true });
      await openRun(page);
      await page.getByTestId("milestone-price-peak").click();
      await page.getByTestId("compare").check();
      await page.waitForTimeout(700);
      await page.screenshot({ path: path.join(out!, `run-${name}.png`), fullPage: true });
    });
  }
});
