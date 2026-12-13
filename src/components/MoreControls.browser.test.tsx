import { afterEach, describe, expect, it } from "vitest";
import { render } from "vitest-browser-react";
import { page } from "vitest/browser";
import "@/styles/theme.css";
import { MoreControls } from "@/components/MoreControls";

// Show more on its own: where open/closed is kept, and the share link standing
// alone when there is nothing else to tuck away. Which pages remember it
// across a reload and the page nav is e2e/controls-visibility.spec.ts.

const START = window.location.href;
const toggle = () => page.getByTestId("more-controls");
const share = () => page.getByTestId("share-link");
const extra = () => page.getByTestId("extra");

describe("MoreControls", () => {
  afterEach(() => {
    localStorage.removeItem("moreControls");
    window.history.replaceState(null, "", START);
  });

  it("opens to its controls and the share link, last", async () => {
    const r = await render(<MoreControls><span data-testid="extra">x</span></MoreControls>);
    await expect.element(extra()).not.toBeInTheDocument();
    await toggle().click();
    await expect.element(extra()).toBeVisible();
    expect(r.container.lastElementChild?.getAttribute("data-testid")).toBe("share-link");
  });

  it("keeps open or closed in localStorage, not the URL", async () => {
    const r = await render(<MoreControls><span data-testid="extra">x</span></MoreControls>);
    await toggle().click();
    expect(localStorage.getItem("moreControls")).toBe("1");
    expect(window.location.search).not.toContain("more=");
    // A new key is a fresh mount, reading its state again.
    await r.rerender(<MoreControls key="again"><span data-testid="extra">x</span></MoreControls>);
    await expect.element(extra()).toBeVisible();
  });

  it("opens for an old link's more=1, and drops it on the first toggle", async () => {
    window.history.replaceState(null, "", `${window.location.pathname}?site=sbs&more=1#c`);
    await render(<MoreControls><span data-testid="extra">x</span></MoreControls>);
    await expect.element(extra()).toBeVisible();
    await toggle().click();
    await expect.element(extra()).not.toBeInTheDocument();
    expect(window.location.search).toBe("?site=sbs");
    expect(window.location.hash).toBe("#c");
  });

  it("with nothing to tuck away, shows the share link and no toggle", async () => {
    await render(<MoreControls>{false}{null}</MoreControls>);
    await expect.element(share()).toBeVisible();
    await expect.element(toggle()).not.toBeInTheDocument();
  });
});
