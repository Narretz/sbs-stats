import { useEffect, useState } from "react";
import { useShareParamsRegistry } from "@/hooks/useShareParams";
import { shareSearch } from "@/utils/shareLink";

type Status = "idle" | "copied" | "failed";

const LABELS: Record<Status, string> = { idle: "Copy link", copied: "Copied", failed: "Copy failed" };
const RESET_MS = 2000;

// The page's share link (utils/shareLink) onto the clipboard: the URL as it
// stands at the click, cut down to the route and the params the page reads.
// No #chart fragment — the link is to the page, not to wherever it was last
// scrolled.
export function ShareLinkButton() {
  const registry = useShareParamsRegistry();
  const [status, setStatus] = useState<Status>("idle");

  useEffect(() => {
    if (status === "idle") return;
    const id = setTimeout(() => setStatus("idle"), RESET_MS);
    return () => clearTimeout(id);
  }, [status]);

  const copy = () => {
    const { origin, pathname, search } = window.location;
    const url = `${origin}${pathname}${shareSearch(search, registry?.owned() ?? new Set())}`;
    // writeText is missing outside a secure context and rejects without
    // permission; either way the button says so rather than claiming a copy.
    Promise.resolve()
      .then(() => navigator.clipboard.writeText(url))
      .then(() => setStatus("copied"), () => setStatus("failed"));
  };

  return (
    <button className="ctl" data-testid="share-link" title="Copy a link to this view" onClick={copy}>
      {LABELS[status]}
    </button>
  );
}
