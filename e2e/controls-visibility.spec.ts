import { test, expect, type Page } from "@playwright/test";

// The sticky controls row (time window, weekday filter, date nav, MAX/MED/TOTAL
// scope) must only appear when it can actually do something. The secondary
// controls sit behind "Show more" (MoreControls); every case here opens it with
// `more=1`, or a scope count of 0 would pass for the wrong reason.
//
// Two ways it used to appear when it couldn't:
//   a) while the DB was still downloading — controls over a loading screen,
//      acting on rows that don't exist yet;
//   b) on a monthly page whose dataset is shorter than the smallest window
//      preset. There the month picker hides itself, the visible window IS the
//      whole dataset, and so "Window data" and "All data" compute identical
//      MAX/MED/TOTAL — a control that invites a click and changes nothing.

const ROW = ".page-controls-sticky";
const SCOPE = "stat-scope-select";

async function counts(page: Page) {
  return {
    row: await page.locator(ROW).count(),
    scope: await page.getByTestId(SCOPE).count(),
    // The month/day range picker is the row's other <select>.
    selects: await page.locator(`${ROW} select`).count(),
  };
}

test.describe("Controls row visibility", () => {
  test("controls appear only once the data has loaded", async ({ page }) => {
    // Hold the DB response open, assert the loading state, then release it and
    // assert the loaded state — one test for the transition rather than two
    // snapshots that could both pass while the change between them is wrong.
    let release!: () => void;
    const held = new Promise<void>((resolve) => { release = resolve; });
    await page.route("**/*.db*", async (route) => {
      await held;
      await route.continue();
    });

    await page.goto("/?site=sbs&page=daily&more=1");
    await expect(page.getByText(/Loading/i).first()).toBeVisible();
    const loading = await counts(page);
    expect(loading.row, "no controls over the loading screen").toBe(0);
    expect(loading.scope).toBe(0);

    release();
    await page.waitForSelector(".recharts-surface");
    const loaded = await counts(page);
    expect(loaded.row, "controls arrive with the charts").toBe(1);
    expect(loaded.scope).toBe(1);
  });

  // Both fixture datasets are deliberately tiny (see e2e/build-fixtures.mjs),
  // so their monthly views sit under the 12-month threshold and the month
  // picker hides itself. Asserted concretely rather than as an if/else on
  // what's rendered: a conditional would go quietly vacuous if the fixtures
  // ever grew, whereas this fails loudly and tells whoever grew them to cover
  // both sides.
  //
  // The row-present side of the rule is covered by the daily tests below —
  // same gate, same component.
  test("gsua monthly is shorter than the smallest window → only the direction picker", async ({ page }) => {
    // Like SBS monthly's unit picker below: the direction filter doesn't
    // depend on the window, so it keeps the row — only the window-dependent
    // controls go.
    await page.goto("/?site=ru-attacks-gsua&page=monthly&more=1");
    await page.waitForSelector(".recharts-surface");
    const c = await counts(page);
    expect(c.row, "the direction picker keeps the row alive").toBe(1);
    expect(c.scope).toBe(0);
    await expect(page.getByTestId("direction-picker")).toBeVisible();
  });

  test("sbs monthly keeps the unit picker but drops the window-dependent controls", async ({ page }) => {
    // SBS monthly is the one page where the row survives a hidden month picker,
    // because the unit filter is not window-dependent — and hiding the control
    // that got you onto a short-history unit would strand you there.
    //
    // The rest of the rule is unchanged: with no window to pick, "Window data"
    // and "All data" would compute identical figures, so the scope toggle still
    // has to go.
    await page.goto("/?site=sbs&page=monthly&more=1");
    await page.waitForSelector(".recharts-surface");
    const c = await counts(page);
    expect(c.row, "the unit picker keeps the row alive").toBe(1);
    expect(c.selects, "only the unit picker — no month range beside it").toBe(1);
    expect(c.scope, "no window to scope against").toBe(0);
    await expect(page.getByTestId("sbs-unit-select")).toBeVisible();
  });

  test("the scope toggle never appears without a window picker", async ({ page }) => {
    // The invariant itself, swept across every fixture-backed view. Wherever a
    // scope control exists there must also be a range picker beside it.
    const views = [
      "sbs&page=daily", "sbs&page=hourly", "sbs&page=monthly",
      "ru-attacks-gsua&page=daily", "ru-attacks-gsua&page=monthly",
      "ru-air-attacks-gsua&page=daily", "ru-air-attacks-gsua&page=monthly",
    ];
    for (const v of views) {
      await page.goto(`/?site=${v}&more=1`);
      await page.waitForSelector(".recharts-surface");
      const c = await counts(page);
      if (c.scope > 0) {
        expect(c.selects, `${v}: scope control needs a range picker beside it`)
          .toBeGreaterThanOrEqual(2);
      }
    }
  });

  test("daily pages always keep their controls", async ({ page }) => {
    // Daily views always have a day-range worth offering, so the gate above
    // must not strip them.
    await page.goto("/?site=ru-air-attacks-gsua&page=daily&more=1");
    await page.waitForSelector(".recharts-surface");
    const c = await counts(page);
    expect(c.row).toBe(1);
    expect(c.scope).toBe(1);
  });

  test("secondary controls sit behind Show more, remembered across reloads and pages", async ({ page }) => {
    // Collapsed by default: the window's length and end stay, its start, the
    // weekday filter and the scope go.
    await page.goto("/?site=sbs&page=daily");
    await page.waitForSelector(".recharts-surface");
    await expect(page.getByTestId("day-range")).toBeVisible();
    await expect(page.getByLabel("End", { exact: true })).toBeVisible();
    await expect(page.getByTestId("window-start")).toHaveCount(0);
    await expect(page.getByTestId(SCOPE)).toHaveCount(0);

    await page.getByTestId("more-controls").click();
    await expect(page.getByTestId("window-start")).toBeVisible();
    await expect(page.getByTestId(SCOPE)).toBeVisible();
    // A preference (localStorage), not part of the view: the URL stays as it was.
    await expect(page).not.toHaveURL(/[?&]more=/);

    await page.reload();
    await page.waitForSelector(".recharts-surface");
    await expect(page.getByTestId(SCOPE)).toBeVisible();
    // …and another page opens the same way.
    await page.getByTestId("nav-hourly").click();
    await expect(page.getByTestId("more-controls")).toHaveAttribute("aria-expanded", "true");

    await page.getByTestId("more-controls").click();
    await page.getByTestId("nav-daily").click();
    await page.waitForSelector(".recharts-surface");
    await expect(page.getByTestId(SCOPE)).toHaveCount(0);
  });
});
