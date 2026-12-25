import { describe, expect, it } from "vitest";
import data from "../../scripts/events/events.json";

const { events } = data;
const INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$/;

describe("events.json", () => {
  it("is in start order, with unique ids", () => {
    const starts = events.map((e) => Date.parse(e.start));
    expect(starts).toEqual([...starts].sort((a, b) => a - b));
    expect(new Set(events.map((e) => e.id)).size).toBe(events.length);
  });

  it("gives start and end as instants with an offset, end after start", () => {
    for (const e of events) {
      expect(e.start, e.id).toMatch(INSTANT);
      expect(e.end, e.id).toMatch(INSTANT);
      expect(Date.parse(e.end), e.id).toBeGreaterThan(Date.parse(e.start));
    }
  });

  it("uses the documented agreement values", () => {
    for (const e of events) {
      expect(["unilateral", "reciprocated", "agreed"], e.id).toContain(e.agreement);
    }
  });

  it("sources the times, the parties and the terms", () => {
    for (const e of events) {
      const covered = new Set(e.sources.flatMap((s) => s.covers));
      const stated = ["start", "end", "declared_by", "agreement"];
      if (e.mediator) stated.push("mediator");
      if (e.scope) stated.push("scope");
      for (const field of stated) expect(covered, `${e.id}: ${field}`).toContain(field);
      for (const s of e.sources) expect(s.quote, `${e.id}: ${s.url}`).not.toBe("");
    }
  });
});
