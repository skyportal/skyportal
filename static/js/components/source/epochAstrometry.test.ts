import { describe, expect, it } from "bun:test";

import type { Annotation } from "../../types/domain";
import {
  type AstrometrySeries,
  astrometryFrames,
  astrometryFromAnnotations,
  astrometryPlotCoordinates,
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
  it("plots a supplied Gaia fit in the same sky plane and time scale", () => {
    const item = gaia([epoch]);
    const [dataset] = astrometryFromAnnotations(source, [
      {
        ...item,
        data: {
          ...item.data,
          model: {
            name: " Synthetic fit ",
            points: [
              { t: 58002, ra: 2, dec: 4 },
              { t: 58000, ra: -1, dec: 3 },
              { t: 58001, ra: 0, dec: 2 },
              { t: 58001, ra: 90, dec: 90 },
              { t: 58003, ra: null, dec: 6 },
            ],
          },
        },
      },
    ]);
    expect(dataset?.model?.name).toBe("Synthetic fit");
    const points = dataset!.model!.points;
    expect(astrometryPlotCoordinates(points, "sky")).toEqual({
      x: [-1, 0, 2],
      y: [3, 2, 4],
    });
    expect(astrometryPlotCoordinates(points, "ra")).toEqual({
      x: [58000, 58001, 58002],
      y: [-1, 0, 2],
    });
    expect(astrometryPlotCoordinates(points, "dec")).toEqual({
      x: [58000, 58001, 58002],
      y: [3, 2, 4],
    });
    expect(dataset?.points[0]?.errorAxes).toHaveLength(1);
  });

  it("uses the legacy dataset's decimal year epochs for model positions", () => {
    const [dataset] = astrometryFromAnnotations(source, [
      annotation(
        {
          observations: [{ t: 2020.5, ra: 2, dec: 1 }],
          model: {
            points: [
              { t: 2020, ra: 1, dec: 0 },
              { t: 2020.5, ra: 2, dec: 1 },
            ],
          },
        },
        "MNTLEAF_ASTROMETRY_KECK",
      ),
    ]);
    expect(dataset?.model?.points.map(({ mjd }) => mjd)).toEqual([
      58849, 59032,
    ]);
    expect(dataset?.points[0]?.mjd).toBe(dataset?.model?.points[1]?.mjd);
  });

  it("keeps the observations when there are too few usable fit samples", () => {
    const item = gaia([epoch]);
    const [dataset] = astrometryFromAnnotations(source, [
      {
        ...item,
        data: {
          ...item.data,
          model: {
            points: [
              { t: 58000, ra: 1, dec: 1 },
              { t: 58002, ra: 2, dec: false },
            ],
          },
        },
      },
    ]);
    expect(dataset?.model).toBeUndefined();
    expect(dataset?.points).toHaveLength(1);
  });
});

describe("overlaying datasets", () => {
  const dataset = (
    id: number,
    data: Partial<AstrometrySeries> = {},
  ): AstrometrySeries => ({
    id,
    name: `Dataset ${id}`,
    type: "offset",
    unit: "mas",
    totalPoints: 1,
    points: [
      { mjd: 58000, ra: -20, dec: -110, errorAxes: [{ ra: 0.5, dec: 0 }] },
    ],
    ...data,
  });
  const reference = { ra: 270.125, dec: -30.25 };
  const ids = (series: AstrometrySeries[]) =>
    astrometryFrames(series).map((frame) => frame.series.map(({ id }) => id));

  it("draws offsets from the same or no stated reference together", () => {
    expect(ids([dataset(1), dataset(2)])).toEqual([[1, 2]]);
    expect(
      ids([
        dataset(1, { reference }),
        dataset(2, { reference: { ...reference, ra: 270.125 + 1e-12 } }),
      ]),
    ).toEqual([[1, 2]]);
  });

  it("separates offsets whose references differ or are only stated for some", () => {
    expect(
      ids([
        dataset(1, { reference }),
        dataset(2, { reference: { ...reference, ra: 270.1250001 } }),
        dataset(3),
        dataset(4, { reference }),
      ]),
    ).toEqual([[1, 4], [2], [3]]);
  });

  it("never mixes offsets, absolute positions and Gaia scans", () => {
    expect(
      ids([
        dataset(1, { reference }),
        dataset(2, { type: "gaia_scan", reference }),
        dataset(3, { type: "absolute", unit: "deg", reference }),
        dataset(4, { type: "absolute", unit: "deg" }),
        dataset(5, { type: "gaia_scan", reference }),
      ]),
    ).toEqual([[1], [2, 5], [3, 4]]);
  });

  it("converts positions, uncertainties and models to the first dataset's unit", () => {
    const [frame] = astrometryFrames([
      dataset(1),
      dataset(2, {
        unit: "arcsec",
        points: [
          {
            mjd: 58500,
            ra: -0.0125,
            dec: 0.25,
            errorAxes: [{ ra: 0, dec: 2 }],
          },
        ],
        model: { name: "Fit", points: [{ mjd: 58500, ra: 0.5, dec: -1 }] },
      }),
    ]);
    expect(frame?.unit).toBe("mas");
    expect(frame?.series[0]).toEqual(dataset(1));
    expect(frame?.series[1]).toMatchObject({
      unit: "mas",
      points: [
        { mjd: 58500, ra: -12.5, dec: 250, errorAxes: [{ ra: 0, dec: 2000 }] },
      ],
      model: { name: "Fit", points: [{ mjd: 58500, ra: 500, dec: -1000 }] },
    });
  });
});
