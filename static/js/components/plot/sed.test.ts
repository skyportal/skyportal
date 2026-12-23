import { describe, expect, it } from "bun:test";

import {
  bestSampledMjd,
  buildSed,
  nuFnu,
  type SedMeasurement,
  type SedPoint,
} from "./sed";

const WAVELENGTHS = { "irac-3.6um": 35500, "pacs-70um": 700000, bad: null };

const measured = (
  flux: number,
  fluxerr: number,
  extra: Partial<SedMeasurement> = {},
): SedMeasurement => ({
  obj_id: "a",
  mjd: 60000,
  filter: "pacs-70um",
  instrument_name: "PACS",
  origin: null,
  flux,
  fluxerr,
  zp: 23.9,
  ...extra,
});

const only = (sed: SedPoint[]) => {
  expect(sed).toHaveLength(1);
  return sed[0]!;
};

describe("buildSed", () => {
  it("combines a band by inverse variance", () => {
    const point = only(
      buildSed(
        [measured(100, 1, { mjd: 1 }), measured(110, 2, { mjd: 5 })],
        WAVELENGTHS,
      ),
    );
    expect(point.flux).toBeCloseTo(102, 6);
    expect(point.fluxerr).toBeCloseTo(1 / Math.sqrt(1.25), 6);
    expect(point).toMatchObject({
      wavelength: 70,
      isLimit: false,
      count: 2,
      mjdMin: 1,
      mjdMax: 5,
    });
  });

  it("detects a source in the mean that no single point detects", () => {
    const points = Array.from({ length: 16 }, () => measured(2, 1));
    expect(only(buildSed(points.slice(0, 1), WAVELENGTHS)).isLimit).toBe(true);
    expect(only(buildSed(points, WAVELENGTHS)).isLimit).toBe(false);
  });

  it("gives a 3 sigma limit above the measured flux, or above zero", () => {
    expect(only(buildSed([measured(2, 1)], WAVELENGTHS))).toMatchObject({
      flux: 5,
      fluxerr: 0,
      isLimit: true,
    });
    expect(only(buildSed([measured(-4, 1)], WAVELENGTHS)).flux).toBe(3);
  });

  it("uses the deepest limiting magnitude where no flux was measured", () => {
    const limit = (limiting_mag: number, zp = 23.9) =>
      measured(0, 1, { flux: null, limiting_mag, zp });
    const point = only(buildSed([limit(18.9), limit(21.4)], WAVELENGTHS));
    expect(point.flux).toBeCloseTo(10, 6);
    expect(point.isLimit).toBe(true);
    // A Vega limit comes with a Vega zero point; the flux is the same.
    expect(only(buildSed([limit(19.4, 21.9)], WAVELENGTHS)).flux).toBeCloseTo(
      10,
      6,
    );
  });

  it("keeps instruments, origins and objects apart, ordered by wavelength", () => {
    const sed = buildSed(
      [
        measured(100, 1),
        measured(100, 1, { origin: "hops" }),
        measured(100, 1, { obj_id: "b" }),
        measured(100, 1, { filter: "irac-3.6um", instrument_name: "IRAC" }),
      ],
      WAVELENGTHS,
    );
    expect(sed).toHaveLength(4);
    expect(sed[0]!.instrument).toBe("IRAC");
  });

  it("keeps the exact frequencies of a radio band apart", () => {
    const at = (frequency_ghz: number) =>
      measured(100, 1, { filter: "bad", altdata: { frequency_ghz } });
    const sed = buildSed([at(5), at(7), at(7)], WAVELENGTHS);
    expect(sed.map((p) => [p.filter, p.count])).toEqual([
      ["7GHz", 2],
      ["5GHz", 1],
    ]);
    expect(sed[1]!.wavelength).toBeCloseTo(59958.49, 2);
  });

  it("skips filters without a wavelength and points outside the window", () => {
    const points = [
      measured(100, 1, { filter: "bad" }),
      measured(100, 1, { filter: "unknown" }),
      measured(100, 1, { mjd: 10 }),
      measured(200, 1, { mjd: 20 }),
    ];
    const sed = buildSed(points, WAVELENGTHS, { mjdRange: [15, 25] });
    expect(only(sed).flux).toBe(200);
  });

  it("corrects for extinction only when asked", () => {
    const point = measured(100, 1, { extinction: 2.5 });
    expect(only(buildSed([point], WAVELENGTHS)).flux).toBeCloseTo(100, 6);
    const corrected = only(
      buildSed([point], WAVELENGTHS, { correctExtinction: true }),
    );
    expect(corrected.flux).toBeCloseTo(1000, 6);
    expect(corrected.fluxerr).toBeCloseTo(10, 6);
  });
});

it("converts 1 Jy at 100 µm to νFν", () => {
  expect(nuFnu(1e6, 100) / 2.99792458e-11).toBeCloseTo(1, 9);
});

describe("bestSampledMjd", () => {
  it("centres on the window with the most filters", () => {
    const at = (mjd: number, filter: string) => measured(1, 1, { mjd, filter });
    const points = [
      at(1, "g"),
      at(1.5, "g"),
      at(100, "g"),
      at(101, "r"),
      at(102, "i"),
      at(200, "r"),
    ];
    expect(bestSampledMjd(points, 3)).toBe(101);
  });

  it("is null without a measured flux", () => {
    expect(bestSampledMjd([measured(0, 1, { flux: null })], 3)).toBeNull();
  });
});
