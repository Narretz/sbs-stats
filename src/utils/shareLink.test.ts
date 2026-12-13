import { describe, expect, it } from "vitest";
import { shareSearch } from "@/utils/shareLink";

const owned = (...keys: string[]) => new Set(keys);

describe("shareSearch", () => {
  it("keeps the route and the page's own params", () => {
    expect(shareSearch("?site=sbs&page=daily&days=7&order=max", owned("days", "order")))
      .toBe("?site=sbs&page=daily&days=7&order=max");
  });

  it("drops params the page doesn't read", () => {
    expect(shareSearch("?charts=d%3Asbs.personnel&site=sbs&page=monthly&days=7&cols=a&months=12", owned("months")))
      .toBe("?site=sbs&page=monthly&months=12");
  });

  it("drops the page's own params when they are empty", () => {
    expect(shareSearch("?site=sbs&page=daily&days=30&weekdays=&date=", owned("days", "weekdays", "date")))
      .toBe("?site=sbs&page=daily&days=30");
  });

  it("puts the route first, the rest in the URL's order", () => {
    expect(shareSearch("?order=max&days=7&page=daily&site=sbs", owned("days", "order")))
      .toBe("?site=sbs&page=daily&order=max&days=7");
  });

  it("keeps a route without a page (the site's default page)", () => {
    expect(shareSearch("?site=rubikon&days=7", owned())).toBe("?site=rubikon");
  });

  it("keeps an unlisted page's view= as its route", () => {
    expect(shareSearch("?view=compare&cols=sbs%3A2026-01&days=7", owned("cols")))
      .toBe("?view=compare&cols=sbs%3A2026-01");
  });

  it("keeps a param's first value only", () => {
    expect(shareSearch("?site=sbs&days=7&days=30", owned("days"))).toBe("?site=sbs&days=7");
  });

  it("is empty for an empty URL", () => {
    expect(shareSearch("", owned("days"))).toBe("");
  });
});
