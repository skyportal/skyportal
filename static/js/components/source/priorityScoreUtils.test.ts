import { describe, it, expect } from "bun:test";

import {
  formatPriorityPillLabel,
  formatPriorityScore,
  getPriorityTrend,
  isPriorityTrendImproved,
} from "./priorityScoreUtils";

describe("formatPriorityScore", () => {
  it("formats typical normalized and large/small scores cleanly", () => {
    expect(formatPriorityScore(0)).toBe("0");
    expect(formatPriorityScore(0.94)).toBe("0.94");
    expect(formatPriorityScore(0.941234)).toBe("0.941");
    expect(formatPriorityScore(12.345)).toBe("12.35");
    expect(formatPriorityScore(250.67)).toBe("250.7");
    expect(formatPriorityScore(1500)).toBe("1.50e+3");
    expect(formatPriorityScore(0.00025)).toBe("2.50e-4");
  });
});

describe("getPriorityTrend and isPriorityTrendImproved", () => {
  it("detects upward, downward, and flat changes", () => {
    expect(getPriorityTrend(0.9, 0.8)).toBe("up");
    expect(getPriorityTrend(0.7, 0.8)).toBe("down");
    expect(getPriorityTrend(0.8, 0.8)).toBe("flat");
    expect(getPriorityTrend(0.8, null)).toBe("flat");
    expect(getPriorityTrend(0.8, undefined)).toBe("flat");
  });

  it("interprets improvement according to higher_is_better", () => {
    expect(isPriorityTrendImproved("up", true)).toBe(true);
    expect(isPriorityTrendImproved("down", true)).toBe(false);
    expect(isPriorityTrendImproved("down", false)).toBe(true);
    expect(isPriorityTrendImproved("up", false)).toBe(false);
    expect(isPriorityTrendImproved("flat", true)).toBeNull();
  });

  it("adds directional arrows to pill labels when score changed", () => {
    expect(formatPriorityPillLabel(0.94, 0.8)).toBe("0.94 ↑");
    expect(formatPriorityPillLabel(0.65, 0.8)).toBe("0.65 ↓");
    expect(formatPriorityPillLabel(0.8, 0.8)).toBe("0.8");
    expect(formatPriorityPillLabel(0.8, null)).toBe("0.8");
  });
});
