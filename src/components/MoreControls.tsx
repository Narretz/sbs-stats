import { Children, useState, type ReactNode } from "react";
import { ShareLinkButton } from "@/components/ShareLinkButton";

// Open or closed is a reader's preference across every page, like the theme,
// kept in localStorage. `more=1` is its old home in the URL, still honoured on
// load so links made before the move open the way they were shared.
const KEY = "moreControls";
const PARAM = "more";

function readOpen(): boolean {
  if (new URLSearchParams(window.location.search).get(PARAM) === "1") return true;
  try { return localStorage.getItem(KEY) === "1"; } catch { return false; }
}

// Drops the old param on the first toggle, so the URL doesn't contradict the
// state. Keeps the hash: a chart anchor should survive the click.
function writeOpen(open: boolean) {
  try { localStorage.setItem(KEY, open ? "1" : "0"); } catch { /* not kept */ }
  const p = new URLSearchParams(window.location.search);
  if (!p.has(PARAM)) return;
  p.delete(PARAM);
  const qs = p.toString();
  window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`);
}

// "Show more / Show less" for a page's secondary chart controls — the window's
// start date, the weekday filter, the bar order, the MAX/MED scope, the tooltip
// sort — and, last, the page's share link. Renders a fragment (button, then the
// children when open) so the children stay items of the page's controls row
// and wrap with it like any other control. With nothing else to tuck away, the
// share link stands on its own: a Show more hiding one button is a click for
// nothing.
export function MoreControls({ children }: { children?: ReactNode }) {
  const [open, setOpen] = useState(readOpen);
  if (Children.toArray(children).length === 0) return <ShareLinkButton />;
  const toggle = () => {
    setOpen(!open);
    writeOpen(!open);
  };
  return (
    <>
      <button className="ctl" data-testid="more-controls" aria-expanded={open} onClick={toggle}>
        {open ? "Show less" : "Show more"}
      </button>
      {open && children}
      {open && <ShareLinkButton />}
    </>
  );
}
