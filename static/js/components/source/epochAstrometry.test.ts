import { describe, expect, it } from "bun:test";

import type { Annotation } from "../../types/domain";
import {
  astrometryFromAnnotations,
  projectedError,
  skyPlaneErrorSegments,
} from "./epochAstrometry";

const source = "synthetic-astrometry";
const annotation = (
  data: Annotation["data"],
  origin = "Epoch astrometry/Gaia",
): Annotation => ({
  id: 1,
  obj_id: source,
  origin,
  created_at: "2026-01-01T00:00:00Z",
  data,
});

const gaia = (observations: unknown[]) =>
  annotation({
    coordinate_type: "gaia_scan",
    coordinate_unit: "mas",
    ra0: 27,
    dec0: -30,
    time_unit: "mjd",
    time_scale: "TCB",
    observations,
  });
const epoch = {
  t: 58000,
  centroid_pos_al: 3,
  centroid_pos_error_al: 2,
  scan_pos_angle: 45,
  calculated_pos_ac: 1,
};

describe("epoch astrometry", () => {
  it("ports the prototype's decimal-year positions and axis-aligned uncertainties", () => {
    const [series] = astrometryFromAnnotations(source, [
      annotation(
        {
          time_unit: "DECIMAL YEAR",
          observations: [
            { t: "2020.5", ra: "3", dec: 4, ra_error: ".3", dec_error: 0.4 },
            { t: "2020", ra: 1, dec: 2, ra_error: -1, dec_error: null },
            { t: 2020, ra: false, dec: 6 },
            { t: 2020, ra: "", dec: 6 },
          ],
        },
        "MNTLEAF_ASTROMETRY_KECK",
      ),
    ]);
    expect(series?.points.map(({ mjd }) => mjd)).toEqual([58849, 59032]);
    expect(series?.points[1]?.errorAxes).toEqual([
      { ra: 0.3, dec: 0 },
      { ra: 0, dec: 0.4 },
    ]);
    expect(series?.points[0]?.errorAxes).toEqual([]);
  });

  it("rotates Gaia positions and ±1σ bars at the individual scan angles", () => {
    const [series] = astrometryFromAnnotations(source, [
      gaia([
        { ...epoch, t: 58002, scan_pos_angle: 90 },
        epoch,
        { ...epoch, t: 58001, scan_pos_angle: 0 },
      ]),
    ]);
    const [diagonal, north, east] = series!.points;
    expect(diagonal!.ra).toBeCloseTo(Math.SQRT2, 10);
    expect(diagonal!.dec).toBeCloseTo(2 * Math.SQRT2, 10);
    expect(diagonal!.calculatedAcrossScan).toBe(true);
    expect(north!.ra).toBeCloseTo(-1, 10);
    expect(north!.dec).toBeCloseTo(3, 10);
    expect(east!.ra).toBeCloseTo(3, 10);
    expect(east!.dec).toBeCloseTo(1, 10);

    const segments = skyPlaneErrorSegments(series!.points);
    expect(segments.x[1]! - segments.x[0]!).toBeCloseTo(2 * Math.SQRT2, 10);
    expect(segments.y[1]! - segments.y[0]!).toBeCloseTo(2 * Math.SQRT2, 10);
    expect(segments.x[2]).toBeNull();
    expect(segments.y[2]).toBeNull();
    expect(projectedError(north!, "ra")).toBeCloseTo(0, 10);
    expect(projectedError(east!, "ra")).toBeCloseTo(2, 10);
  });

  it("uses measured across-scan coordinates and propagates both uncertainties", () => {
    const [series] = astrometryFromAnnotations(source, [
      gaia([
        { ...epoch, centroid_pos_ac: -2, centroid_pos_error_ac: 4 },
        { ...epoch, centroid_pos_error_ac: 99 },
        { ...epoch, calculated_pos_ac: null },
        { ...epoch, scan_pos_angle: null },
      ]),
    ]);
    expect(series?.points).toHaveLength(2);
    const [measured, calculated] = series!.points;
    expect(measured!.calculatedAcrossScan).toBe(false);
    expect(measured!.ra).toBeCloseTo(5 / Math.SQRT2, 10);
    expect(measured!.dec).toBeCloseTo(1 / Math.SQRT2, 10);
    expect(projectedError(measured!, "ra")).toBeCloseTo(Math.sqrt(10), 10);
    expect(projectedError(measured!, "dec")).toBeCloseTo(Math.sqrt(10), 10);
    expect(calculated!.errorAxes).toHaveLength(1);
  });

  it("does not read other sources or unrelated annotations", () => {
    const item = gaia([epoch]);
    expect(
      astrometryFromAnnotations(source, [
        { ...item, obj_id: "another-source" },
        { ...item, origin: "unrelated annotations" },
        { ...item, data: { ...item.data, ra0: null } },
      ]),
    ).toEqual([]);
  });

  it("limits long datasets while retaining both endpoint epochs", () => {
    const item = gaia(
      Array.from({ length: 2010 }, (_, index) => ({
        ...epoch,
        t: 58000 + index,
      })),
    );
    const [series] = astrometryFromAnnotations(source, [item]);
    expect(series?.totalPoints).toBe(2010);
    expect(series?.points).toHaveLength(2000);
    expect(series?.points[0]?.mjd).toBe(58000);
    expect(series?.points.at(-1)?.mjd).toBe(60009);
  });
});
