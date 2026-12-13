import { createContext, useContext, useEffect } from "react";

// Which URL params the view on screen reads, for its share link
// (utils/shareLink). Whatever reads a param from the URL registers it here
// while mounted — a page its days=, useBarOrder its order=, a chart the base=
// behind its MAX/MED — so the link knows a page's params without a list per
// page to keep in step with the code. Counted, since several components can
// read the same one.
export interface ShareParamsRegistry {
  add: (key: string) => void;
  remove: (key: string) => void;
  owned: () => ReadonlySet<string>;
}

export function createShareParamsRegistry(): ShareParamsRegistry {
  const counts = new Map<string, number>();
  return {
    add: (k) => counts.set(k, (counts.get(k) ?? 0) + 1),
    remove: (k) => {
      const n = (counts.get(k) ?? 0) - 1;
      if (n > 0) counts.set(k, n);
      else counts.delete(k);
    },
    owned: () => new Set(counts.keys()),
  };
}

// Context + hook only, so this stays Fast-Refresh-clean; the provider lives in
// ShareParamsProvider.tsx. Null outside one (a component mounted on its own in
// a browser test): registering is then a no-op.
export const ShareParamsContext = createContext<ShareParamsRegistry | null>(null);

export function useShareParams(...keys: string[]) {
  const registry = useContext(ShareParamsContext);
  const joined = keys.join(",");
  useEffect(() => {
    if (!registry) return;
    const ks = joined.split(",");
    ks.forEach(registry.add);
    return () => ks.forEach(registry.remove);
  }, [registry, joined]);
}

export function useShareParamsRegistry() {
  return useContext(ShareParamsContext);
}
