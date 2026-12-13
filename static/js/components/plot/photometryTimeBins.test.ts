import { describe, expect, it } from "bun:test";

import {
  binPhotometryInTime,
  binnedPhotometryMagnitude,
  fluxToMagnitude,
  magnitudeToFlux,
} from "./photometryTimeBins";

type Sample = {
  mjd: number;
  flux: number;
  error: number;
  series: string;
  count?: number;
};

const sample = (
  mjd: number,
  flux: number,
  error: number,
  series = "g",
): Sample => ({ mjd, flux, error, series });

const bin = (points: Sample[], widthMinutes = 1440) =>
  binPhotometryInTime(
    points,
    widthMinutes,
    (point) => point.series,
    (point) => point,
    (first, mjd, flux, error, count) => ({ ...first, mjd, flux, error, count }),
  );

describe("photometry time bins", () => {
  it("weights the flux and timestamp and propagates independent errors", () => {
    const [result] = bin([sample(60000.25, 4, 1), sample(60000.75, -1, 2)]);
    expect(result.flux).toBeCloseTo(3);
    expect(result.mjd).toBeCloseTo(60000.35, 8);
    expect(result.error).toBeCloseTo(Math.sqrt(0.8));
    expect(result.count).toBe(2);
  });

  it("keeps separate time windows, series, and points with unusable errors", () => {
    const points = [
      sample(60000.999, 4, 1),
      sample(60001, 6, 1),
      sample(60001.01, 12, 1, "r"),
      sample(60001.02, 14, 0),
      sample(60001.03, 20, NaN),
    ];
    expect(bin(points)).toEqual(points);
    expect(bin(points, 0)).toBe(points);
  });

  it("can detect a stack of individually subthreshold forced measurements", () => {
    const points = [sample(60000.25, 2.5, 1), sample(60000.75, 2.5, 1)];
    expect(binnedPhotometryMagnitude(2.5, 1, 23.9, 3)).toBeNull();
    const [stack] = bin(points);
    expect(
      binnedPhotometryMagnitude(stack.flux, stack.error, 23.9, 3),
    ).not.toBeNull();

    const [signedStack] = bin([...points, sample(60000.5, -2.5, 1)]);
    expect(signedStack.flux).toBeCloseTo(2.5 / 3);
    expect(
      binnedPhotometryMagnitude(signedStack.flux, signedStack.error, 23.9, 3),
    ).toBeNull();
  });

  it("uses a custom fractional width and leaves unresolvable bins unstacked", () => {
    const points = [
      sample(60000 + 0.5 / 1440, 4, 1),
      sample(60000 + 2 / 1440, 6, 1),
      sample(60000 + 3 / 1440, 8, 1),
    ];
    expect(bin(points, 2.5).map(({ flux, count }) => [flux, count])).toEqual([
      [5, 2],
      [8, undefined],
    ]);
    expect(bin(points, 1e-320)).toEqual(points);
  });

  it("bins magnitudes in flux before propagating the uncertainty back", () => {
    const zp = 23.9;
    const bright = magnitudeToFlux(zp, 0.1, zp);
    const faint = magnitudeToFlux(zp + 2.5, 1, zp);
    const [result] = bin([
      sample(60000.25, bright.flux, bright.error),
      sample(60000.75, faint.flux, faint.error),
    ]);
    const { value, uncertainty } = fluxToMagnitude(
      result.flux,
      result.error,
      zp,
    );
    expect(result.flux).toBeCloseTo(0.55);
    expect(value).toBeCloseTo(24.5490933, 6);
    expect(uncertainty).toBeCloseTo(0.1 / (0.55 * Math.sqrt(2)), 8);
  });
});
