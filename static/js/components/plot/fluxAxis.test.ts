import { describe, expect, it } from "bun:test";

import {
  fadesBelowReference,
  fluxExtent,
  fluxLinthresh,
  symlogErrorBars,
  type FluxPoint,
} from "./fluxAxis";
import { symlogForward, symlogInverse } from "./symlogAxis";

const measured = (flux: number, error: number): FluxPoint => ({
  value: flux,
  bar: error,
  flux,
  error,
});

const forced = (nights: number[], flux: number, fluxerr = 15) =>
  nights.map((night) => ({
    mjd: 60000.3 + night,
    origin: "fp",
    flux,
    fluxerr,
  }));

const range = (length: number) => Array.from({ length }, (_, i) => i);

describe("fadesBelowReference", () => {
  const baseline = forced(range(100), 5);

  it("needs significant negative fluxes on three nights", () => {
    expect(
      fadesBelowReference([...baseline, ...forced([10, 20, 30], -480)]),
    ).toBe(true);
    expect(
      fadesBelowReference([...baseline, ...forced([10, 10, 10, 20], -480)]),
    ).toBe(false);
    expect(
      fadesBelowReference([...baseline, ...forced([10, 20, 30], -70)]),
    ).toBe(false);
  });

  it("ignores a few outliers in a long light curve", () => {
    expect(
      fadesBelowReference([
        ...forced(range(1000), 5),
        ...forced([10, 20, 30, 40], -480),
      ]),
    ).toBe(false);
  });

  it("counts forced photometry only, and nothing without an error", () => {
    const dips = forced([1, 2, 3, 4], -480);
    expect(
      fadesBelowReference(dips.map((point) => ({ ...point, origin: "None" }))),
    ).toBe(false);
    expect(
      fadesBelowReference(dips.map((point) => ({ ...point, fluxerr: null }))),
    ).toBe(false);
    expect(fadesBelowReference([])).toBe(false);
  });
});

describe("fluxExtent", () => {
  const dips = range(20).map((i) => measured(-24 * i, 15));

  it("leaves out points that are uncertain and not significant", () => {
    expect(
      fluxExtent([...dips, measured(12000, 12000), measured(-2900, 1500)]),
    ).toEqual([-471, 15]);
  });

  it("keeps a bright peak whatever its error", () => {
    expect(fluxExtent([...dips, measured(20000, 400)])).toEqual([-471, 20400]);
  });

  it("judges an upper limit by its measurement, not its height", () => {
    const limit = { value: 60000, bar: 0, flux: 9000, error: 12000 };
    expect(fluxExtent([...dips, limit])).toEqual([-471, 15]);
  });

  it("keeps points without an error", () => {
    expect(fluxExtent([...dips, { value: 900, bar: 0 }])).toEqual([-471, 900]);
    expect(fluxExtent([{ value: 3, bar: 0 }])).toEqual([3, 3]);
  });

  it("is null when there is nothing to span", () => {
    expect(fluxExtent([])).toBeNull();
    expect(fluxExtent([{ value: NaN, bar: 1 }])).toBeNull();
  });
});

describe("fluxLinthresh", () => {
  it("is five times the median error, unmoved by junk", () => {
    expect(
      fluxLinthresh([
        measured(0, 10),
        measured(0, 15),
        measured(0, 15),
        measured(0, 20),
        measured(0, 12000),
      ]),
    ).toBe(75);
  });

  it("falls back to the fluxes when no point has an error", () => {
    expect(fluxLinthresh([{ value: 20, bar: 0 }])).toBeCloseTo(10);
  });
});

describe("symlogErrorBars", () => {
  it("ends the bars at the true flux limits", () => {
    const { y, array, arrayminus } = symlogErrorBars([-480, 5], [20, 15], 75);
    expect(y[0]).toBe(symlogForward(-480, 75));
    expect(symlogInverse(y[0]! + array[0]!, 75)).toBeCloseTo(-460);
    expect(symlogInverse(y[0]! - arrayminus[0]!, 75)).toBeCloseTo(-500);
    expect(symlogInverse(y[1]! - arrayminus[1]!, 75)).toBeCloseTo(-10);
  });
});
