import { describe, expect, it } from "bun:test";

import { findAnnotationPeriod, periodFromData } from "./annotationPeriod";

const BANDPASSES = ["f146", "ztfg", "ztfr"];

describe("periodFromData", () => {
  it("reads a period key in any case", () => {
    expect(periodFromData({ period: 0.5 })).toBe(0.5);
    expect(periodFromData({ Period: 1.25 })).toBe(1.25);
    expect(periodFromData({ PERIOD: "2.5" })).toBe(2.5);
  });

  it("falls back to a per-filter period key", () => {
    expect(
      periodFromData({ mag_f146: 21.8, period_f146: 0.24106 }, BANDPASSES),
    ).toBe(0.24106);
  });

  it("prefers the plain key to per-filter keys", () => {
    expect(periodFromData({ period_f146: 0.4, period: 0.8 }, BANDPASSES)).toBe(
      0.8,
    );
  });

  it("takes per-filter keys in name order", () => {
    expect(
      periodFromData({ period_ztfr: 0.3, period_ztfg: 0.31 }, BANDPASSES),
    ).toBe(0.31);
  });

  it("ignores period_ keys whose suffix is not a bandpass", () => {
    expect(
      periodFromData({ period_h: 11.836, period_err: 0.01 }, BANDPASSES),
    ).toBe(null);
    expect(periodFromData({ period_f146: 0.4 })).toBe(null);
  });

  it("skips values that are not positive numbers", () => {
    expect(
      periodFromData(
        { period: "", period_shape: "eclipse", period_f146: 0.4 },
        BANDPASSES,
      ),
    ).toBe(0.4);
    expect(
      periodFromData(
        { period: 0, period_ztfg: -1, period_ztfr: null },
        BANDPASSES,
      ),
    ).toBe(null);
  });

  it("ignores keys that only contain the word period", () => {
    expect(periodFromData({ n_period: 3, catalog_period: 0.5 })).toBe(null);
    expect(periodFromData(null)).toBe(null);
  });
});

describe("findAnnotationPeriod", () => {
  it("uses the most recently created annotation with a period", () => {
    const annotations = [
      { data: { period: 1 }, created_at: "2026-01-01T00:00:00" },
      { data: { period_f146: 2 }, created_at: "2026-03-01T00:00:00" },
      { data: { mag: 20 }, created_at: "2026-04-01T00:00:00" },
    ];
    expect(findAnnotationPeriod(annotations, BANDPASSES)).toBe(2);
  });

  it("orders by creation even when an older annotation was modified later", () => {
    const annotations = [
      {
        data: { period_f146: 0.13 },
        created_at: "2026-01-01T00:00:00",
        modified: "2026-06-01T00:00:00",
      },
      {
        data: { period: 0.26 },
        created_at: "2026-02-01T00:00:00",
        modified: "2026-02-01T00:00:00",
      },
    ];
    expect(findAnnotationPeriod(annotations, BANDPASSES)).toBe(0.26);
  });

  it("falls back to modified and handles missing annotations", () => {
    const annotations = [
      { data: { period: 1 }, modified: "2026-05-01T00:00:00" },
      { data: { period: 3 }, modified: "2026-02-01T00:00:00" },
    ];
    expect(findAnnotationPeriod(annotations)).toBe(1);
    expect(findAnnotationPeriod(null)).toBe(null);
    expect(findAnnotationPeriod([])).toBe(null);
  });

  it("does not sort frozen input in place", () => {
    const annotations = Object.freeze([
      Object.freeze({ data: { period: 1 }, created_at: "2026-01-01T00:00:00" }),
      Object.freeze({ data: { period: 2 }, created_at: "2026-02-01T00:00:00" }),
    ]);
    expect(findAnnotationPeriod(annotations as any)).toBe(2);
  });
});
