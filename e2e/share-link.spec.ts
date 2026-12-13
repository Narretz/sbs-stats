import { test, expect, type Page } from "@playwright/test";

// "Copy link", behind Show more (in plain view where there is nothing else to
// tuck away, and on the compare and missiles pages): the route plus the params
// the page on screen reads (useShareParams), non-empty. What the link drops is the URL's passengers — the home page's
// charts=, the compare page's cols=, another page's days= carried over by the
// page nav, an emptied weekdays=. The rule
// itself is utils/shareLink.test.ts; here, that real pages register what they
// read and stop when they unmount.

// The clipboard, captured rather than read back: no permission prompt to grant.
async function captureClipboard(page: Page) {
  await page.addInitScript(() => {
    navigator.clipboard.writeText = async (text: string) => {
      (window as unknown as { __copied: string }).__copied = text;
    };
  });
}

async function copiedSearch(page: Page): Promise<string> {
  const share = page.getByTestId("share-link");
  await share.or(page.getByTestId("more-controls")).first().waitFor();
  if (!(await share.isVisible())) await page.getByTestId("more-controls").click();
  await share.click();
  await expect(share).toHaveText("Copied");
  const copied = await page.evaluate(() => (window as unknown as { __copied: string }).__copied);
  return new URL(copied).search;
}

test("a daily page's link keeps its own params and drops the rest", async ({ page }) => {
  await captureClipboard(page);
  await page.goto("/?charts=d%3Asbs.personnel&cols=sbs%3A2026-01&site=sbs&page=daily&days=7&weekdays=&order=max&base=all&more=1#personnel");
  await page.waitForSelector(".recharts-surface");
  expect(await copiedSearch(page)).toBe("?site=sbs&page=daily&days=7&order=max&base=all");
});

test("after the page nav, the daily page's params no longer belong to the link", async ({ page }) => {
  await captureClipboard(page);
  await page.goto("/?site=sbs&page=daily&days=7&weekdays=1,2&unit=");
  await page.waitForSelector(".recharts-surface");
  await page.getByTestId("nav-monthly").click();
  await page.waitForSelector(".recharts-surface");
  // Still in the address bar, carried by the nav — but monthly reads neither.
  await expect(page).toHaveURL(/days=7/);
  expect(await copiedSearch(page)).toBe("?site=sbs&page=monthly");
});

test("the compare page's link keeps its columns and settings, not a site page's params", async ({ page }) => {
  await captureClipboard(page);
  await page.goto("/?view=compare&cols=sbs%3A2026-01&pct=prev&days=7&charts=x");
  expect(await copiedSearch(page)).toBe("?view=compare&cols=sbs%3A2026-01&pct=prev");
});

test("the missiles page's link keeps its view", async ({ page }) => {
  await captureClipboard(page);
  await page.goto("/?site=ru-missiles-hur&missiles-view=stockpile&days=7");
  expect(await copiedSearch(page)).toBe("?site=ru-missiles-hur&missiles-view=stockpile");
});
