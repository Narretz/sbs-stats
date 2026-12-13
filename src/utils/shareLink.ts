// The query string of a page's share link: the route plus the
// params the page on screen actually reads, each only when it has a value.
// Everything else the URL has picked up on the way — the home page's charts=,
// another page's days= carried over by the site/page nav, a compare page's
// cols=, an emptied weekdays= — is left out, so the link opens the same view
// and nothing else. Which params a page reads is what it registered through
// useShareParams; the route — site and page, or an unlisted page's view= —
// is always kept.
const ROUTE_PARAMS = ["site", "page", "view"];

export function shareSearch(search: string, owned: ReadonlySet<string>): string {
  const p = new URLSearchParams(search);
  const out = new URLSearchParams();
  for (const k of ROUTE_PARAMS) {
    const v = p.get(k);
    if (v) out.set(k, v);
  }
  // In the URL's own order, so a link reads like the address it came from.
  for (const [k, v] of p) {
    if (!ROUTE_PARAMS.includes(k) && owned.has(k) && v !== "" && !out.has(k)) out.set(k, v);
  }
  const qs = out.toString();
  return qs ? `?${qs}` : "";
}
