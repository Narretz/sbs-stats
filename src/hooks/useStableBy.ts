import { useState } from "react";

// `value`, kept as the same object for as long as `key` stays the same: a
// render-time snapshot for memos and effects that should only rerun when the
// part of `value` that `key` spells out has changed. Adjusts its state during
// render (React's pattern for state derived from props), so a new key is seen
// in the same render, not one later.
export function useStableBy<T>(value: T, key: string): T {
  const [held, setHeld] = useState({ key, value });
  if (held.key !== key) {
    setHeld({ key, value });
    return value;
  }
  return held.value;
}
