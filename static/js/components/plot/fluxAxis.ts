import type { PhotometryPoint } from "../../ducks/photometry";
import { isForcedPhotometry } from "../../utils/forcedPhotometry";
import { computeSymlogLinthresh, symlogForward } from "./symlogAxis";

const DIP_SIGMA = 5;
const DIP_MIN_NIGHTS = 3;
const DIP_MIN_FRACTION = 0.01;
const UNCERTAIN_ERROR_RATIO = 5;
const WELL_MEASURED_SNR = 5;
const SYMLOG_LINEAR_SIGMA = 5;

// One point of the flux view: `value` ± `bar` as drawn, and the measurement
// behind it. An upper limit is drawn away from its measured flux, without a bar.
export type FluxPoint = {
  value: number;
  bar: number;
  flux?: number | null;
  error?: number | null;
};

const median = (values: number[]): number | null => {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)] ?? null;
};

export const typicalError = (points: Pick<FluxPoint, "error">[]) =>
  median(
    points.flatMap(({ error }) =>
      error && Number.isFinite(error) && error > 0 ? [error] : [],
    ),
  );

// Whether the source drops significantly below its reference image. Needing
// several nights and a share of the points keeps a few bad images from counting.
export function fadesBelowReference(
  points: Partial<PhotometryPoint>[],
): boolean {
  const forced = points.filter(
    ({ origin, flux, fluxerr }) =>
      isForcedPhotometry(origin) && flux != null && fluxerr > 0,
  );
  const dips = forced.filter(
    ({ flux, fluxerr }) => flux < -DIP_SIGMA * fluxerr,
  );
  const nights = new Set(dips.map(({ mjd }) => Math.floor(mjd)));
  return (
    nights.size >= DIP_MIN_NIGHTS &&
    dips.length >= DIP_MIN_FRACTION * forced.length
  );
}

// The span of the points as drawn. Points far more uncertain than the typical
// one are left out unless they are significant, so junk cannot stretch the axis
// and a bright peak is never cut.
export function fluxExtent(points: FluxPoint[]): [number, number] | null {
  const maxError = UNCERTAIN_ERROR_RATIO * (typicalError(points) ?? Infinity);
  let lo = Infinity;
  let hi = -Infinity;
  points.forEach(({ value, bar, flux, error }) => {
    const uncertain =
      error != null &&
      error > maxError &&
      Math.abs(flux ?? 0) < WELL_MEASURED_SNR * error;
    if (uncertain || !Number.isFinite(value)) return;
    lo = Math.min(lo, value - (bar || 0));
    hi = Math.max(hi, value + (bar || 0));
  });
  return lo <= hi ? [lo, hi] : null;
}

// Linear out to the significance limit of a typical point, so the noise around
// zero stays compact.
export function fluxLinthresh(points: FluxPoint[]): number {
  const error = typicalError(points);
  return error
    ? SYMLOG_LINEAR_SIGMA * error
    : computeSymlogLinthresh(points.map(({ value }) => value));
}

// `y` and its error bars on a symlog axis, where equal errors up and down no
// longer have equal lengths.
export function symlogErrorBars(
  values: number[],
  bars: number[],
  linthresh: number,
) {
  const y = values.map((value) => symlogForward(value, linthresh));
  const edge = (index: number, sign: number) =>
    symlogForward(values[index]! + sign * (bars[index] || 0), linthresh);
  return {
    y,
    array: y.map((center, index) => edge(index, 1) - center),
    arrayminus: y.map((center, index) => center - edge(index, -1)),
  };
}
