import { test, expect } from "@playwright/test";
import { FIXED_TODAY } from "./build-fixtures.mjs";

// The direction-coverage summary reaching the GSUA daily page: the composition
// chart's header line, "N% of attacks attributed", computed in
// DirectionCoverageChart from the page's coverage rows. The fixture's
// canonical post attributes 60% of each day's combat engagements to Pokrovsk,
// so that is what the line reads. (The fixture also double-posts that report;
// that it is counted once is a rule of the coverage SQL, held in
// src/utils/gsuaSql.test.ts — a regression there would read 100% here too, but
// that test is where it is pinned down.)
test("the daily page shows the window's direction-coverage summary", async ({ page }) => {
  await page.goto("/?site=ru-attacks-gsua&page=daily");
  await page.waitForSelector(".recharts-surface");
  await expect(page.getByText(/60% of attacks attributed/)).toBeVisible();
});

// The monthly stack's end-of-month projection reaching the screen: the legend
// entry, and the month in progress's tooltip carrying the Projected column and
// its basis. The arithmetic is src/utils/gsuaDirections.test.ts.
test("the monthly composition chart projects the month in progress", async ({ page }) => {
  // The fixture is today and the days before it; on the 1st the month has no
  // complete day, so nothing to project from.
  test.skip(FIXED_TODAY.endsWith("-01"), "no complete day in the month yet");
  await page.goto("/?site=ru-attacks-gsua&page=monthly");
  const card = page.locator(".chart-card#combat-engagements-composition-by-direction");
  await expect(card.getByText("Projected (month in progress)")).toBeVisible();

  await card.scrollIntoViewIfNeeded();
  const svg = card.locator("svg.recharts-surface").first();
  const box = (await svg.boundingBox())!;
  await svg.click({ position: { x: box.width - 12, y: box.height * 0.5 } });
  const sheet = page.locator(".chart-sheet[data-open]");
  await expect(sheet).toContainText("Projected");
  await expect(sheet).toContainText(/\d+ of \d+ days/);
});

// The posts behind a pinned day, linked in the sheet: the one the figures
// come from first. The ordering and labels are src/utils/sources.test.ts.
test("a pinned GSUA day links the report its figures come from", async ({ page }) => {
  await page.goto("/?site=ru-attacks-gsua&page=daily&days=7");
  const card = page.locator(".chart-card#combat-engagements");
  await card.scrollIntoViewIfNeeded();
  const svg = card.locator("svg.recharts-surface").first();
  const box = (await svg.boundingBox())!;
  await svg.click({ position: { x: box.width * 0.5, y: box.height * 0.5 } });
  const sources = page.locator(".chart-sheet[data-open] .chart-sheet-sources");
  await sources.getByRole("button", { name: /Sources \(\d+\)/ }).click();
  await expect(sources.locator("a").first()).toHaveAttribute("href", "https://t.me/test");
  // Linked as when it went up, then the report's "as of" time.
  await expect(sources.locator("a").first()).toHaveText(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2} Kyiv ↗$/);
  await expect(sources).toContainText(/as of \d{4}-\d{2}-\d{2} \d{2}:\d{2} Kyiv/);
});
