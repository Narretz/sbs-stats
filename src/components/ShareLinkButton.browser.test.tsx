import { afterEach, describe, expect, it, vi } from "vitest";
import { render } from "vitest-browser-react";
import { page } from "vitest/browser";
import "@/styles/theme.css";
import { ShareLinkButton } from "@/components/ShareLinkButton";
import { ShareParamsProvider } from "@/hooks/ShareParamsProvider";
import { useShareParams } from "@/hooks/useShareParams";

// The button on its own, under a provider, beside a stand-in for a page that
// reads days= and order=. Which params a real page reads, and that the link
// reopens it, is e2e/share-link.spec.ts.

function Reader({ keys }: { keys: string[] }) {
  useShareParams(...keys);
  return null;
}

const START = window.location.href;

function at(search: string) {
  window.history.replaceState(null, "", `${window.location.pathname}${search}#some-chart`);
}

const button = () => page.getByTestId("share-link");

describe("ShareLinkButton", () => {
  afterEach(() => {
    window.history.replaceState(null, "", START);
    vi.restoreAllMocks();
  });

  it("copies the route and the mounted readers' params, no fragment", async () => {
    const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    at("?charts=d%3Ax&site=sbs&page=daily&days=7&weekdays=&order=max&cols=a");
    await render(
      <ShareParamsProvider>
        <Reader keys={["days", "weekdays"]} />
        <Reader keys={["order"]} />
        <ShareLinkButton />
      </ShareParamsProvider>,
    );
    await button().click();
    expect(write).toHaveBeenCalledWith(`${window.location.origin}${window.location.pathname}?site=sbs&page=daily&days=7&order=max`);
    await expect.element(button()).toHaveTextContent("Copied");
  });

  it("forgets a reader's params once it unmounts", async () => {
    const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    at("?site=sbs&page=daily&days=7&order=max");
    const ui = (withOrder: boolean) => (
      <ShareParamsProvider>
        <Reader keys={["days"]} />
        {withOrder && <Reader keys={["order"]} />}
        <ShareLinkButton />
      </ShareParamsProvider>
    );
    const r = await render(ui(true));
    await r.rerender(ui(false));
    await button().click();
    expect(write).toHaveBeenCalledWith(`${window.location.origin}${window.location.pathname}?site=sbs&page=daily&days=7`);
  });

  it("says so when the clipboard refuses, then resets", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
      at("?site=sbs");
      await render(<ShareParamsProvider><ShareLinkButton /></ShareParamsProvider>);
      await button().click();
      await expect.element(button()).toHaveTextContent("Copy failed");
      vi.advanceTimersByTime(2000);
      await expect.element(button()).toHaveTextContent("Copy link");
    } finally {
      vi.useRealTimers();
    }
  });
});
