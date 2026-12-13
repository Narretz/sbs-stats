import { useState, type ReactNode } from "react";
import { ShareParamsContext, createShareParamsRegistry } from "@/hooks/useShareParams";

export function ShareParamsProvider({ children }: { children: ReactNode }) {
  const [registry] = useState(createShareParamsRegistry);
  return <ShareParamsContext.Provider value={registry}>{children}</ShareParamsContext.Provider>;
}
