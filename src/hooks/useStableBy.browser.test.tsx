import { useEffect } from "react";
import { describe, expect, it } from "vitest";
import { render } from "vitest-browser-react";
import { useStableBy } from "@/hooks/useStableBy";

// The held value, and an effect on it, across renders that do and don't
// change the key — what the home page's fetch effect relies on to sit out a
// chart rename.

type Item = { id: string; label: string };

function Probe({ value, onEffect }: { value: Item[]; onEffect: (v: Item[]) => void }) {
  const held = useStableBy(value, value.map((v) => v.id).join(","));
  useEffect(() => { onEffect(held); }, [held, onEffect]);
  return null;
}

describe("useStableBy", () => {
  it("keeps the first object while the key holds, and takes the new one when it changes", async () => {
    const seen: Item[][] = [];
    const onEffect = (v: Item[]) => { seen.push(v); };
    const first = [{ id: "a", label: "A" }];
    const r = await render(<Probe value={first} onEffect={onEffect} />);
    // Same key, new object (a relabel): no new effect run.
    await r.rerender(<Probe value={[{ id: "a", label: "renamed" }]} onEffect={onEffect} />);
    expect(seen).toEqual([first]);
    expect(seen[0]).toBe(first);
    // New key: the effect sees the new value.
    const next = [{ id: "a", label: "renamed" }, { id: "b", label: "B" }];
    await r.rerender(<Probe value={next} onEffect={onEffect} />);
    expect(seen).toHaveLength(2);
    expect(seen[1]).toBe(next);
  });
});
