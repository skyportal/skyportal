import { describe, expect, it } from "bun:test";

import {
  buildSymlogTicks,
  computeSymlogLinthresh,
  computeSymlogRange,
  formatSymlogTick,
  symlogForward,
  symlogInverse,
} from "./symlogAxis";

describe("symlogForward / symlogInverse", () => {
  it("is odd, zero-preserving, strictly increasing, and invertible across 0", () => {
    const L = 0.1;
    expect(symlogForward(0, L)).toBe(0);
    expect(symlogInverse(0, L)).toBe(0);

    const samples = [-500, -10, -1, -0.1, -0.02, 0, 0.02, 0.1, 1, 10, 500];
    const transformed = samples.map((y) => symlogForward(y, L));
    for (let i = 1; i < transformed.length; i += 1) {
      expect(transformed[i]!).toBeGreaterThan(transformed[i - 1]!);
    }
    for (let i = 0; i < samples.length; i += 1) {
      expect(symlogForward(-samples[i]!, L)).toBeCloseTo(
        -symlogForward(samples[i]!, L),
        10,
      );
      expect(symlogInverse(transformed[i]!, L)).toBeCloseTo(samples[i]!, 8);
    }
  });

  it("compresses bright emission lines relative to the continuum", () => {
    const L = 0.1;
    const continuum = symlogForward(1, L);
    const hAlpha = symlogForward(100, L);
    // In linear space H-alpha is 100x the continuum; in symlog it is ~3x.
    expect(hAlpha / continuum).toBeLessThan(3.5);
    expect(hAlpha / continuum).toBeGreaterThan(2.5);
  });
});

describe("computeSymlogLinthresh", () => {
  it("picks a power-of-10 threshold at the continuum/noise scale", () => {
    // Normalized continuum ~1 with negative noise and a booming H-alpha peak.
    const fluxes = [-0.5, -0.2, 0.4, 0.8, 1.0, 1.1, 1.2, 150];
    expect(computeSymlogLinthresh(fluxes)).toBeCloseTo(0.1, 12);
  });

  it("scales cleanly to raw physical fluxes (~1e-16)", () => {
    const fluxes = [-3e-17, 1e-16, 1.5e-16, 2e-16, 2.5e-16, 5e-14];
    expect(computeSymlogLinthresh(fluxes)).toBeCloseTo(1e-16, 25);
  });

  it("caps linthresh on zero-dominated spectra and falls back to 1 for all zeros", () => {
    expect(computeSymlogLinthresh([0, 0, 0])).toBe(1);
    const mostlyTiny = [1e-12, 1e-12, 1e-12, 1e-12, 100];
    expect(computeSymlogLinthresh(mostlyTiny)).toBeCloseTo(1e-3, 12);
  });
});

describe("computeSymlogRange", () => {
  it("includes both negative dips and unclipped bright peaks", () => {
    const L = 0.1;
    const [lo, hi] = computeSymlogRange(-5, 200, L);
    expect(lo).toBeLessThan(symlogForward(-5, L));
    expect(hi).toBeGreaterThan(symlogForward(200, L));
  });

  it("gives a small margin below 0 when all fluxes are non-negative", () => {
    const L = 0.1;
    const [lo, hi] = computeSymlogRange(0, 50, L);
    expect(lo).toBeLessThan(0);
    expect(hi).toBeGreaterThan(symlogForward(50, L));
  });
});

describe("formatSymlogTick", () => {
  it("formats zero, ordinary decimals, and scientific powers cleanly", () => {
    expect(formatSymlogTick(0)).toBe("0");
    expect(formatSymlogTick(-0.1)).toBe("-0.1");
    expect(formatSymlogTick(100)).toBe("100");
    expect(formatSymlogTick(1e-16)).toBe("10<sup>-16</sup>");
    expect(formatSymlogTick(-1e-16)).toBe("-10<sup>-16</sup>");
    expect(formatSymlogTick(2e-16)).toBe("2\u00d710<sup>-16</sup>");
  });
});

describe("buildSymlogTicks", () => {
  it("includes 0 plus symmetric positive and negative decade ticks", () => {
    const L = 0.1;
    const [lo, hi] = computeSymlogRange(-5, 200, L);
    const { tickvals, ticktext } = buildSymlogTicks(lo, hi, L);
    expect(ticktext).toContain("0");
    expect(ticktext).toContain("-1");
    expect(ticktext).toContain("1");
    expect(ticktext).toContain("10");
    expect(ticktext).toContain("100");
    expect(tickvals.length).toBe(ticktext.length);
    for (let i = 1; i < tickvals.length; i += 1) {
      expect(tickvals[i]!).toBeGreaterThan(tickvals[i - 1]!);
    }
  });

  it("generates linear ticks when zoomed inside the linear zone around 0", () => {
    const L = 1;
    const lo = symlogForward(-0.5, L);
    const hi = symlogForward(0.5, L);
    const { ticktext } = buildSymlogTicks(lo, hi, L);
    expect(ticktext).toContain("0");
    expect(ticktext.length).toBeGreaterThanOrEqual(3);
  });
});
