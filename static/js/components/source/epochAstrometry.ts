import type { Annotation } from "../../types/domain";

const MAX_PLOT_POINTS = 2000;
const MS_PER_DAY = 86_400_000;
const EPOCH_MJD = 40587;
const MAS_PER_UNIT = { mas: 1, arcsec: 1000, deg: 3_600_000 };

type CoordinateType = "offset" | "absolute" | "gaia_scan";
type CoordinateUnit = "mas" | "arcsec" | "deg";
type TimeUnit = "mjd" | "decimal year";
type Offset = { ra: number; dec: number };
type EpochPosition = Offset & { mjd: number };
export type AstrometryView = "sky" | "ra" | "dec";

export interface AstrometryPoint extends EpochPosition {
  errorAxes: Offset[];
  scanAngle?: number;
  calculatedAcrossScan?: boolean;
}

export interface AstrometrySeries {
  id: number;
  name: string;
  type: CoordinateType;
  unit: CoordinateUnit;
  timeScale?: string;
  reference?: Offset;
  points: AstrometryPoint[];
  totalPoints: number;
  model?: { name?: string; points: EpochPosition[] };
}

/** Datasets whose coordinates can share axes, all in the frame's unit. */
export interface AstrometryFrame {
  key: string;
  type: CoordinateType;
  unit: CoordinateUnit;
  reference?: Offset;
  series: AstrometrySeries[];
}

function finite(value: unknown): number | undefined {
  if (
    typeof value !== "number" &&
    !(typeof value === "string" && value.trim())
  ) {
    return undefined;
  }
  const number = Number(value);
  return Number.isFinite(number) ? number : undefined;
}

function uncertainty(value: unknown): number | undefined {
  const number = finite(value);
  return number !== undefined && number >= 0 ? number : undefined;
}

function position(raValue: unknown, decValue: unknown): Offset | undefined {
  const ra = finite(raValue);
  const dec = finite(decValue);
  return ra !== undefined && dec !== undefined ? { ra, dec } : undefined;
}

// setUTCFullYear handles years below 100 without the Date.UTC century offset.
function startOfYear(year: number): number {
  const date = new Date(0);
  date.setUTCFullYear(year);
  return date.valueOf();
}

function epochMjd(t: number, unit: TimeUnit): number {
  if (unit === "mjd") return t;
  const year = Math.floor(t);
  const start = startOfYear(year);
  const end = startOfYear(year + 1);
  return EPOCH_MJD + (start + (t - year) * (end - start)) / MS_PER_DAY;
}

function sampleEpochs<T>(points: T[]): T[] {
  if (points.length <= MAX_PLOT_POINTS) return points;
  return Array.from(
    { length: MAX_PLOT_POINTS },
    (_, index) =>
      points[
        Math.floor((index * (points.length - 1)) / (MAX_PLOT_POINTS - 1))
      ]!,
  );
}

function parseModel(
  value: unknown,
  timeUnit: TimeUnit,
): AstrometrySeries["model"] {
  if (!value || typeof value !== "object") return undefined;
  const { name, points } = value as { name?: unknown; points?: unknown };
  if (!Array.isArray(points)) return undefined;
  const byEpoch = new Map<number, EpochPosition>();
  for (const point of points) {
    if (!point || typeof point !== "object") continue;
    const row = point as Record<string, unknown>;
    const t = finite(row["t"]);
    const coordinates = position(row["ra"], row["dec"]);
    if (t === undefined || !coordinates) continue;
    const mjd = epochMjd(t, timeUnit);
    if (!Number.isFinite(mjd) || byEpoch.has(mjd)) continue;
    byEpoch.set(mjd, { mjd, ...coordinates });
  }
  if (byEpoch.size < 2) return undefined;
  return {
    ...(typeof name === "string" && name.trim() && { name: name.trim() }),
    points: sampleEpochs([...byEpoch.values()].sort((a, b) => a.mjd - b.mjd)),
  };
}

function pointFromRow(
  row: Record<string, unknown>,
  type: CoordinateType,
  timeUnit: TimeUnit,
): AstrometryPoint | undefined {
  const t = finite(row["t"]);
  if (t === undefined) return undefined;
  const mjd = epochMjd(t, timeUnit);
  if (!Number.isFinite(mjd)) return undefined;

  if (type !== "gaia_scan") {
    const coordinates = position(row["ra"], row["dec"]);
    if (!coordinates) return undefined;

    const raError = uncertainty(row["ra_error"]);
    const decError = uncertainty(row["dec_error"]);
    const errorAxes: Offset[] = [];
    if (raError !== undefined) errorAxes.push({ ra: raError, dec: 0 });
    if (decError !== undefined) errorAxes.push({ ra: 0, dec: decError });
    return { mjd, ...coordinates, errorAxes };
  }

  const along = finite(row["centroid_pos_al"]);
  const measuredAcross = finite(row["centroid_pos_ac"]);
  const across = measuredAcross ?? finite(row["calculated_pos_ac"]);
  const angle = finite(row["scan_pos_angle"]);
  const alongError = uncertainty(row["centroid_pos_error_al"]);
  if (
    along === undefined ||
    across === undefined ||
    angle === undefined ||
    alongError === undefined
  ) {
    return undefined;
  }

  // Gaia DR4 equation 4.143. Position angle is measured east from north.
  const radians = ((angle % 360) * Math.PI) / 180;
  const sin = Math.sin(radians);
  const cos = Math.cos(radians);
  const errorAxes = [{ ra: alongError * sin, dec: alongError * cos }];
  const acrossError = uncertainty(row["centroid_pos_error_ac"]);
  if (measuredAcross !== undefined && acrossError !== undefined) {
    errorAxes.push({ ra: -acrossError * cos, dec: acrossError * sin });
  }
  return {
    mjd,
    ra: along * sin - across * cos,
    dec: along * cos + across * sin,
    errorAxes,
    scanAngle: angle,
    calculatedAcrossScan: measuredAcross === undefined,
  };
}

export function astrometryFromAnnotations(
  sourceId: string,
  annotations: readonly Annotation[],
): AstrometrySeries[] {
  return annotations.flatMap(({ id, origin, data, obj_id }) => {
    if (
      obj_id !== sourceId ||
      !Array.isArray(data?.["observations"]) ||
      !(
        origin.startsWith("Epoch astrometry/") ||
        origin.startsWith("MNTLEAF_ASTROMETRY_")
      )
    ) {
      return [];
    }
    const type = data["coordinate_type"] ?? "offset";
    const unit = data["coordinate_unit"] ?? "mas";
    if (
      (type !== "offset" && type !== "absolute" && type !== "gaia_scan") ||
      (unit !== "mas" && unit !== "arcsec" && unit !== "deg")
    ) {
      return [];
    }
    const declaredTimeUnit =
      typeof data["time_unit"] === "string"
        ? data["time_unit"].toLowerCase()
        : undefined;
    const timeUnit =
      declaredTimeUnit ?? (type === "gaia_scan" ? "mjd" : "decimal year");
    if (timeUnit !== "mjd" && timeUnit !== "decimal year") return [];

    const reference = position(data["ra0"], data["dec0"]);
    if (
      type === "gaia_scan" &&
      (unit !== "mas" ||
        !reference ||
        reference.ra < 0 ||
        reference.ra >= 360 ||
        Math.abs(reference.dec) > 90)
    ) {
      return [];
    }

    const points = data["observations"]
      .flatMap((row: unknown): AstrometryPoint[] => {
        if (!row || typeof row !== "object") return [];
        const point = pointFromRow(
          row as Record<string, unknown>,
          type,
          timeUnit,
        );
        return point ? [point] : [];
      })
      .sort((a, b) => a.mjd - b.mjd);
    if (points.length === 0) return [];

    const name =
      typeof data["instrument"] === "string" && data["instrument"].trim()
        ? data["instrument"]
        : origin;
    const timeScale =
      typeof data["time_scale"] === "string" ? data["time_scale"].trim() : "";
    const totalPoints = points.length;
    const model = parseModel(data["model"], timeUnit);
    return [
      {
        id,
        name,
        type,
        unit,
        ...(timeScale && { timeScale }),
        ...(reference && { reference }),
        totalPoints,
        points: sampleEpochs(points),
        ...(model && { model }),
      },
    ];
  });
}

function inUnit(
  series: AstrometrySeries,
  unit: CoordinateUnit,
): AstrometrySeries {
  if (series.unit === unit) return series;
  const factor = MAS_PER_UNIT[series.unit] / MAS_PER_UNIT[unit];
  const scale = ({ ra, dec }: Offset) => ({
    ra: ra * factor,
    dec: dec * factor,
  });
  const { model } = series;
  return {
    ...series,
    unit,
    points: series.points.map((point) => ({
      ...point,
      ...scale(point),
      errorAxes: point.errorAxes.map(scale),
    })),
    ...(model && {
      model: {
        ...model,
        points: model.points.map((point) => ({ ...point, ...scale(point) })),
      },
    }),
  };
}

// Offsets are not shifted between references: a stated position can be coarser
// than the offsets themselves. 1e-9 deg is 0.004 mas.
function frameKey({ type, reference }: AstrometrySeries): string {
  return type === "absolute" || !reference
    ? type
    : `${type} ${reference.ra.toFixed(9)} ${reference.dec.toFixed(9)}`;
}

export function astrometryFrames(
  series: readonly AstrometrySeries[],
): AstrometryFrame[] {
  const frames = new Map<string, AstrometryFrame>();
  for (const item of series) {
    const { type, unit, reference } = item;
    const key = frameKey(item);
    const frame = frames.get(key);
    if (frame) {
      frame.series.push(inUnit(item, frame.unit));
    } else {
      frames.set(key, {
        key,
        type,
        unit,
        ...(reference && { reference }),
        series: [item],
      });
    }
  }
  return [...frames.values()];
}

export function astrometryPlotCoordinates(
  points: readonly EpochPosition[],
  view: AstrometryView,
) {
  return {
    x: points.map((point) => (view === "sky" ? point.ra : point.mjd)),
    y: points.map((point) => (view === "ra" ? point.ra : point.dec)),
  };
}

export function skyPlaneErrorSegments(points: readonly AstrometryPoint[]) {
  const x: (number | null)[] = [];
  const y: (number | null)[] = [];
  for (const point of points) {
    for (const { ra, dec } of point.errorAxes) {
      if (ra === 0 && dec === 0) continue;
      x.push(point.ra - ra, point.ra + ra, null);
      y.push(point.dec - dec, point.dec + dec, null);
    }
  }
  return { x, y };
}

export function projectedError(
  point: AstrometryPoint,
  coordinate: keyof Offset,
): number | undefined {
  if (!point.errorAxes.length) return undefined;
  return Math.hypot(...point.errorAxes.map((axis) => axis[coordinate]));
}
