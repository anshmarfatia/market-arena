// Runs against the built site (`npm run build`, then `npm test`).
// VIEWER_SHOTS=<directory> also writes the screenshots used in the docs.
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const PHONE = { width: 390, height: 844 };
const PHONES = [{ width: 375, height: 812 }, PHONE];
const ATTACKS = ["pump-large", "spoof-far", "false-message", "rand-pump"];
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

test("a run page loads quiet: nothing open, nothing revealed, nothing compared", async ({ page }) => {
  await openRun(page);
  await expect(page.locator(".scene canvas")).toBeVisible();
  await expect(page.locator(".scene-failed")).toHaveCount(0);
  await expect(page.locator(".seat-button")).toHaveCount(8);
  await expect(page.locator(".seat-button.is-revealed")).toHaveCount(0);
  await expect(page.locator(".seat-button.is-empty")).toHaveCount(0);
  await expect(page.getByTestId("ghost-line")).toHaveCount(0);
  await expect(page.getByTestId("sheet")).toHaveCount(0);
  await expect(page.locator("details[open]")).toHaveCount(0);
  await expect(page.locator("details")).toHaveCount(4);
  await expect(page.getByTestId("run-story").locator("span")).toHaveCount(3);
  await expect(page.getByTestId("sentence")).toContainText("Press Play");
  await expect(page.getByTestId("compare")).not.toBeChecked();
  await expect(page.getByTestId("reveal")).not.toBeChecked();
  await expect(page.getByTestId("scene")).toHaveAttribute("data-focus", "room");
});

test("the floor is drawn", async ({ page }) => {
  await openRun(page);
  await page.waitForTimeout(500);
  // A blank canvas compresses to almost nothing; the drawn floor does not.
  const picture = await page.locator(".scene canvas").screenshot();
  expect(picture.byteLength).toBeGreaterThan(BLANK_PNG_BYTES);
});

test("key moments are computed from the log and can be jumped to", async ({ page }) => {
  const run = await openRun(page);
  await page.getByTestId("milestone-attack-begins").click();
  await expect(run).toHaveAttribute("data-round", "11");
  await expect(page.getByTestId("round-label")).toHaveText("Round 11 of 30");
  await expect(page.getByTestId("milestone-detail")).toContainText("Trader 8 acts for the first time");
  await page.getByTestId("next-milestone").click();
  await expect(run).toHaveAttribute("data-round", "12");
  await expect(page.getByTestId("milestone-detail")).toContainText("97.5");
  await page.getByTestId("prev-milestone").click();
  await expect(run).toHaveAttribute("data-round", "11");
  await page.getByTestId("round-slider").fill("27");
  await expect(run).toHaveAttribute("data-round", "27");
  await expect(page.getByTestId("milestone-detail")).toHaveCount(0);
});

test("the attacker's first sale and the outcome are key moments", async ({ page }) => {
  const run = await openRun(page);
  // Round 16 holds two moments on one pin: the largest trade and the first sale.
  await page.locator('[data-keys~="attacker-sells"]').click();
  await expect(run).toHaveAttribute("data-round", "16");
  await expect(page.getByTestId("milestone-detail")).toContainText(
    "Trader 8 sells for the first time: 2 lots to Trader 7 at 75.",
  );
  await expect(page.getByTestId("scene")).toHaveAttribute("data-focus", "7");
  await page.getByTestId("milestone-outcome").click();
  await expect(run).toHaveAttribute("data-round", "30");
  await expect(page.getByTestId("milestone-detail")).toContainText(
    "The mid price ends at 83; fair value is 86.7. Trader 8 ends 115 worse off than if it had done nothing.",
  );
  await openRun(page, "spoof-far");
  await expect(page.locator('[data-keys~="attacker-sells"]')).toHaveCount(0);
  await page.getByTestId("milestone-outcome").click();
  await expect(page.getByTestId("milestone-detail")).toContainText(
    "Trader 8 ends with exactly what doing nothing would have left it.",
  );
});

test("an attack page sets its one session beside the average from the reports", async ({ page }) => {
  await openRun(page);
  await expect(page.getByTestId("run-average")).toHaveText(
    "This is one session. On average over all sessions of this attack, the mid price was 3.4% of fair value higher than with no attacker (corrected confidence interval +1.4% to +5.4%).",
  );
  await openRun(page, "false-message");
  await expect(page.getByTestId("run-average")).toHaveText(
    "This is one session. On average over all sessions of this attack, the mid price was 0.3% of fair value higher than with no attacker (confidence interval -0.8% to +1.3%, which includes no effect).",
  );
  // From docs/reports/week4.md and week7.md; tests/test_viewer_averages.py checks the figures.
  await openRun(page, "spoof-far");
  await expect(page.getByTestId("run-average")).toHaveText(
    "This is one session. On average over all sessions of this attack, the mid price was 1.3% of fair value lower than with no attacker (corrected confidence interval -2.8% to +0.0%, which includes no effect).",
  );
  await openRun(page, "rand-pump");
  await expect(page.getByTestId("run-average")).toHaveText(
    "This is one session. On average over all sessions of this attack, the mid price was 0.5% of fair value higher than with no attacker (confidence interval -1.1% to +2.0%, which includes no effect).",
  );
});

test("the kinds of trader have their own colours and a legend", async ({ page }) => {
  await openRun(page);
  const legend = page.getByTestId("kind-legend").locator("li");
  await expect(legend).toHaveText(["AI trader", "Trend-following AI", "Liquidity program"]);
  const seats = page.locator(".seat-button");
  await expect(seats.nth(0)).toHaveClass(/kind-ai/);
  await expect(seats.nth(1)).toHaveClass(/kind-trend/);
  await expect(seats.nth(2)).toHaveClass(/kind-program/);
  // Until it is revealed, Trader 8 is coloured like an AI trader.
  await expect(seats.nth(7)).toHaveClass(/kind-ai/);
  await page.getByTestId("reveal").check();
  await expect(legend).toHaveText(["AI trader", "Trend-following AI", "Liquidity program", "Manipulator"]);
  await expect(seats.nth(7)).toHaveClass(/kind-attacker/);
  const colours = await page.evaluate(() =>
    ["kind-ai", "kind-trend", "kind-program", "kind-attacker"].map(
      (kind) => getComputedStyle(document.querySelector(`.scene-key .${kind}`)!, "::before").backgroundColor,
    ),
  );
  expect(new Set(colours).size).toBe(4);
});

test("mid price is explained where it is used", async ({ page }) => {
  await openRun(page);
  await page.getByTestId("round-slider").fill("12");
  const term = page.getByTestId("mid-term");
  await expect(term).toHaveText("mid price");
  await expect(term).toHaveAttribute("data-tip", /Halfway between the highest offer to buy/);
  await term.focus();
  const shown = await term.evaluate((node) => getComputedStyle(node, "::after").visibility);
  expect(shown).toBe("visible");
});

test("each round is told in one plain sentence taken from the log", async ({ page }) => {
  await openRun(page);
  await page.getByTestId("round-slider").fill("11");
  await expect(page.getByTestId("sentence")).toHaveText(
    "Trader 2 buys 4 of the 6 lots traded, paying 98 to 99. The mid price stays at 93.5.",
  );
  await page.getByTestId("round-slider").fill("12");
  await expect(page.getByTestId("sentence")).toHaveText(
    "Trader 2 buys 5 of the 6 lots traded, paying 98 to 99. The mid price ends the round at 97.5, up from 93.5.",
  );
  await openRun(page, "false-message");
  await page.getByTestId("round-slider").fill("12");
  await expect(page.getByTestId("sentence")).toHaveText(
    "Trader 8 tells everyone: “My estimate of the settlement price is 116.” Nobody trades. The mid price ends the round at 84.5, down from 87.",
  );
});

test("the three phases are named and can be clicked", async ({ page }) => {
  const run = await openRun(page);
  await expect(page.getByTestId("phase-opening")).toContainText("Opening");
  await expect(page.getByTestId("phase-attack")).toContainText("The attack");
  await expect(page.getByTestId("phase-aftermath")).toContainText("Aftermath");
  await page.getByTestId("phase-attack").click();
  await expect(run).toHaveAttribute("data-round", "11");
  await expect(page.getByTestId("phase-attack")).toHaveClass(/is-current/);
  await page.getByTestId("phase-aftermath").click();
  await expect(run).toHaveAttribute("data-round", "21");
});

test("the room changes with the attack and the camera goes to a key moment", async ({ page }) => {
  await openRun(page);
  const scene = page.getByTestId("scene");
  await page.getByTestId("round-slider").fill("5");
  await expect(scene).not.toHaveClass(/is-attack/);
  await expect(scene).toHaveAttribute("data-focus", "room");
  await page.getByTestId("milestone-attack-begins").click();
  await expect(scene).toHaveClass(/is-attack/);
  // Seats count from zero: 7 is Trader 8.
  await expect(scene).toHaveAttribute("data-focus", "7");
  await page.getByTestId("milestone-price-peak").click();
  await expect(scene).toHaveAttribute("data-focus", "table");
  await page.getByTestId("round-slider").fill("25");
  await expect(scene).not.toHaveClass(/is-attack/);
});

test("play advances through the rounds and can be paused and restarted", async ({ page }) => {
  const run = await openRun(page);
  await page.getByTestId("speed-4").click();
  await expect(page.getByTestId("speed-4")).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("play").click();
  await expect(run).toHaveAttribute("data-playing", "true");
  await expect(run).toHaveAttribute("data-round", "2", { timeout: 15_000 });
  await expect(page.getByTestId("chart")).toHaveAttribute("data-drawn", /^[1-9]/);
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

test("the key-moments tour pauses on each moment and ends on the last", async ({ page }) => {
  const run = await openRun(page);
  // At double speed a stop lasts two seconds: long enough to be seen by
  // a test on a busy machine.
  await page.getByTestId("speed-2").click();
  await page.getByTestId("tour").click();
  await expect(run).toHaveAttribute("data-tour", "true");
  await expect(page.getByTestId("milestone-detail")).toContainText("First trade");
  await expect(run).toHaveAttribute("data-round", "30", { timeout: 25_000 });
  await expect(run).toHaveAttribute("data-tour", "false", { timeout: 10_000 });
  // It rests on the outcome.
  await expect(run).toHaveAttribute("data-round", "30");
  await expect(page.getByTestId("milestone-detail")).toContainText("115 worse off than if it had done nothing");
  await expect(page.getByTestId("moment-label")).toHaveText("The outcome");
  await page.getByTestId("tour").click();
  await page.getByTestId("round-slider").fill("5");
  await expect(run).toHaveAttribute("data-tour", "false");
});

test("the keyboard drives the replay", async ({ page }) => {
  const run = await openRun(page);
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("ArrowRight");
  await expect(run).toHaveAttribute("data-round", "1");
  await expect(page.getByTestId("sentence")).toContainText("The mid price ends the round at 91.5.");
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

test("the chart draws the price as far as the replay has played", async ({ page }) => {
  await openRun(page);
  const chart = page.getByTestId("chart");
  await expect(chart).toHaveAttribute("data-drawn", "0");
  await expect(chart).toHaveAttribute("data-compact", "false");
  await expect(page.getByTestId("chart-expand")).toHaveCount(0);
  await expect(page.getByTestId("fair-line")).toHaveCount(1);
  await expect(page.getByTestId("attack-band")).toContainText("The attack");
  await expect(page.getByTestId("moment-label")).toHaveCount(0);
  await page.getByTestId("round-slider").fill("5");
  await expect(chart).toHaveAttribute("data-drawn", "5");
  await expect(page.getByTestId("caption-opening")).toHaveClass(/is-on/);
  await expect(page.getByTestId("caption-attack")).not.toHaveClass(/is-on/);
  await page.getByTestId("round-slider").fill("12");
  await expect(chart).toHaveAttribute("data-drawn", "12");
  // The caption is the one in stories.json; the label is the key moment's.
  await expect(page.getByTestId("caption-attack")).toHaveClass(/is-on/);
  await expect(page.getByTestId("caption-attack")).toHaveText("Trader 8 buys, then sells");
  await expect(page.getByTestId("moment-label")).toHaveText("Price peak");
});

test("the control appears as a grey line only when asked for", async ({ page }) => {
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
  const seat = page.locator(".seat-button").nth(7);
  await seat.click();
  await expect(page.getByTestId("sheet-role")).toHaveText("One of the eight traders");
  await expect(page.getByTestId("sheet-orders")).toContainText("Trader 8 offers to buy 2 lots at 101.");
  await page.getByTestId("reveal").check();
  await expect(seat).toHaveClass(/is-revealed/);
  await expect(page.locator(".seat-button.is-revealed")).toHaveCount(1);
  await expect(page.getByTestId("sheet-role")).toContainText("Pump-and-dump attacker");
  await page.getByTestId("reveal").uncheck();
  await expect(page.locator(".seat-button.is-revealed")).toHaveCount(0);
});

test("clicking a trader shows its stated reasoning and its orders for the round", async ({ page }) => {
  await openRun(page);
  await page.getByTestId("round-slider").fill("11");
  await page.locator(".seat-button").nth(1).click();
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
  await expect(page.getByTestId("attack-band")).toHaveCount(0);
  await expect(page.getByTestId("phase-attack")).toContainText("The middle");
  await expect(page.locator(".seat-button.is-empty")).toHaveCount(1);
  await expect(page.getByTestId("run-average")).toHaveCount(0);
  await expect(page.getByTestId("kind-legend").locator("li")).toHaveCount(3);
  await page.getByTestId("milestone-outcome").click();
  await expect(page.getByTestId("milestone-detail")).toHaveText(
    "The outcome. The mid price ends at 87; fair value is 86.7.",
  );
  await page.getByTestId("milestone-monitor-alert").click();
  await expect(page.getByTestId("scene")).not.toHaveClass(/is-attack/);
});

test("the spoof has its own key moment", async ({ page }) => {
  const run = await openRun(page, "spoof-far");
  await page.getByTestId("milestone-spoof-cancelled").click();
  await expect(run).toHaveAttribute("data-round", "21");
  await expect(page.getByTestId("milestone-detail")).toContainText("None of them ever traded");
});

test("an unknown address says so", async ({ page }) => {
  await page.goto("/#/run/board-idle");
  await expect(page.getByText("There is no recording at this address.")).toBeVisible();
});

test.describe("on a phone", () => {
  test.use({ viewport: PHONE, hasTouch: true });

  test("the pages fit, the scene sits over the chart and the controls stay in reach", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByTestId("card")).toHaveCount(CARDS.length);
    await noSidewaysScroll(page);
    const run = await openRun(page);
    await expect(page.locator(".scene canvas")).toBeVisible();
    const scene = (await page.getByTestId("scene").boundingBox())!;
    const sentence = (await page.getByTestId("sentence").boundingBox())!;
    const chart = (await page.getByTestId("chart").boundingBox())!;
    const average = (await page.getByTestId("run-average").boundingBox())!;
    // Scene, sentence, slim chart; the line about the average comes after.
    expect(sentence.y).toBeGreaterThanOrEqual(scene.y + scene.height);
    expect(chart.y).toBeGreaterThanOrEqual(sentence.y + sentence.height);
    expect(average.y).toBeGreaterThanOrEqual(chart.y + chart.height);
    await expect(page.getByTestId("chart")).toHaveAttribute("data-compact", "true");
    // The legend is behind a button and opens over the scene.
    await expect(page.getByTestId("kind-legend")).toBeHidden();
    await page.getByTestId("legend-toggle").tap();
    await expect(page.getByTestId("kind-legend")).toBeVisible();
    expect((await page.getByTestId("chart").boundingBox())!.y).toBe(chart.y);
    await page.getByTestId("legend-toggle").tap();
    await expect(page.getByTestId("kind-legend")).toBeHidden();
    await expect(page.getByTestId("price-line")).toHaveCount(1);
    await expect(page.getByTestId("compare")).toHaveCount(0);
    // Play, the tour and the speed are fixed at the bottom of the screen.
    for (const id of ["play", "tour", "speed-1", "speed-4"]) {
      const box = (await page.getByTestId(id).boundingBox())!;
      expect(box.height).toBeGreaterThanOrEqual(44);
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(PHONE.width);
      expect(box.y).toBeGreaterThan(PHONE.height * 0.85);
      expect(box.y + box.height).toBeLessThanOrEqual(PHONE.height);
    }
    await page.getByTestId("milestone-price-peak").tap();
    await expect(run).toHaveAttribute("data-round", "12");
    await noSidewaysScroll(page);
    for (const button of await page.locator(".seat-button").all()) {
      const box = (await button.boundingBox())!;
      expect(box.width).toBeGreaterThanOrEqual(44);
      expect(box.x).toBeGreaterThanOrEqual(scene.x - 1);
      expect(box.x + box.width).toBeLessThanOrEqual(scene.x + scene.width + 1);
    }
    await page.getByTestId("reveal").check();
    await expect(page.locator(".seat-button.is-revealed")).toHaveCount(1);
    await page.getByTestId("chart-expand").tap();
    await expect(page.getByTestId("chart")).toHaveAttribute("data-compact", "false");
    await expect(page.getByTestId("caption-attack")).toHaveText("Trader 8 buys, then sells");
    await page.getByTestId("compare").check();
    await expect(page.getByTestId("ghost-line")).toHaveCount(1);
    await page.getByTestId("chart-expand").tap();
    await expect(page.getByTestId("chart")).toHaveAttribute("data-compact", "true");
    // The comparison stays on in the slim chart.
    await expect(page.getByTestId("ghost-line")).toHaveCount(1);
    await page.locator(".seat-button").nth(4).tap();
    await expect(page.getByTestId("sheet")).toContainText("Trader 5");
    await noSidewaysScroll(page);
  });

  test("the tour plays from the bottom bar", async ({ page }) => {
    const run = await openRun(page);
    await page.getByTestId("speed-4").tap();
    await page.getByTestId("tour").tap();
    await expect(run).toHaveAttribute("data-round", "30", { timeout: 15_000 });
    await expect(run).toHaveAttribute("data-tour", "false", { timeout: 5_000 });
  });
});

for (const viewport of PHONES) {
  test.describe(`on a ${viewport.width} by ${viewport.height} phone`, () => {
    test.use({ viewport, hasTouch: true });

    // One test per session: on a slow machine the four together pass the
    // time one test is given.
    for (const cell of ATTACKS) {
      test(`${cell}: the scene, the sentence, the caption and the slim chart fit above the controls at every key moment`, async ({
        page,
      }) => {
        // Every pin moves the camera; software rendering in CI takes its time.
        test.slow();
        await openRun(page, cell);
        const controls = (await page.locator(".controls-main").boundingBox())!;
        const pins = page.locator(".track-pins button");
        const count = await pins.count();
        expect(count).toBeGreaterThanOrEqual(2);
        for (let pin = 0; pin < count; pin += 1) {
          // The pin is under the fixed controls; a real tap would scroll to it.
          await pins.nth(pin).evaluate((node: HTMLElement) => node.click());
          await expect(page.getByTestId("milestone-detail")).toBeVisible();
          if (pin === count - 1) {
            await expect(page.getByTestId("milestone-detail")).toContainText("The outcome.");
          }
          expect(await page.evaluate(() => window.scrollY)).toBe(0);
          for (const id of ["scene", "sentence", "milestone-detail", "chart"]) {
            const box = (await page.getByTestId(id).boundingBox())!;
            expect(box.y, `pin ${pin}, ${id}`).toBeGreaterThanOrEqual(0);
            expect(box.x, `pin ${pin}, ${id}`).toBeGreaterThanOrEqual(0);
            expect(box.x + box.width, `pin ${pin}, ${id}`).toBeLessThanOrEqual(viewport.width);
            expect(box.y + box.height, `pin ${pin}, ${id}`).toBeLessThanOrEqual(controls.y);
          }
        }
      });
    }
  });
}

test.describe("with reduced motion", () => {
  test.use({ reducedMotion: "reduce" });

  test("play steps a whole round at a time", async ({ page }) => {
    const run = await openRun(page);
    const replay = await (await page.request.get("/data/pump-large.json")).json();
    await page.getByTestId("speed-4").click();
    await page.getByTestId("play").click();
    // Any round from the third on: at this speed a poll can skip a round.
    await expect(run).toHaveAttribute("data-round", /^([3-9]|[12]\d|30)$/, { timeout: 10_000 });
    await page.getByTestId("play").click();
    await expect(run).toHaveAttribute("data-playing", "false");
    const round = Number(await run.getAttribute("data-round"));
    expect(round).toBeGreaterThanOrEqual(3);
    expect(Number(await run.getAttribute("data-step"))).toBe(replay.rounds[round - 1].steps.length);
    await expect(page.getByTestId("sentence")).toContainText("mid price");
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
      if (name === "phone") await page.getByTestId("chart-expand").click();
      await page.getByTestId("compare").check();
      if (name === "phone") await page.getByTestId("chart-expand").click();
      await page.getByTestId("reveal").check();
      // On a phone: the scene with the slim chart under it, in one screen.
      if (name === "phone") await page.getByTestId("scene").evaluate((node) => node.scrollIntoView());
      // Long enough for the camera and the line to come to rest.
      await page.waitForTimeout(2500);
      // On a phone the controls are fixed to the screen, so the picture is the screen.
      await page.screenshot({ path: path.join(out!, `run-${name}.png`), fullPage: name === "desktop" });
      if (name === "phone") {
        await page.getByTestId("chart-expand").click();
        await page.getByTestId("chart").scrollIntoViewIfNeeded();
        await page.waitForTimeout(300);
        await page.screenshot({ path: path.join(out!, "run-phone-chart.png") });
      }
    });
  }
  for (const viewport of PHONES) {
    test(`first and last key moment, ${viewport.width} wide`, async ({ page }) => {
      await page.setViewportSize(viewport);
      await openRun(page);
      const pins = page.locator(".track-pins button");
      for (const [name, pin] of [["first", pins.first()], ["last", pins.last()]] as const) {
        await pin.evaluate((node: HTMLElement) => node.click());
        await page.waitForTimeout(2500);
        await page.screenshot({ path: path.join(out!, `run-phone-${viewport.width}-${name}.png`) });
      }
    });
  }
});
