const MINUTES_PER_DAY = 1440;
const MAG_ERROR_FACTOR = 2.5 / Math.log(10);

const formatBinNumber = new Intl.NumberFormat(undefined, {
  maximumSignificantDigits: 6,
});

export function formatTimeBin(minutes: number) {
  if (minutes === 0) return "Off";
  if (minutes >= MINUTES_PER_DAY) {
    return `${formatBinNumber.format(minutes / MINUTES_PER_DAY)} ${minutes === MINUTES_PER_DAY ? "day" : "days"}`;
  }
  if (minutes >= 60) return `${formatBinNumber.format(minutes / 60)} hr`;
  return `${formatBinNumber.format(minutes)} min`;
}

type FluxMeasurement = { flux: number; error: number };

export function magnitudeToFlux(
  mag: number,
  magError: number,
  zeroPoint: number,
): FluxMeasurement {
  const flux = 10 ** (-0.4 * (mag - zeroPoint));
  return { flux, error: (magError / MAG_ERROR_FACTOR) * flux };
}

export function fluxToMagnitude(
  flux: number,
  error: number,
  zeroPoint: number,
) {
  return {
    value: zeroPoint - 2.5 * Math.log10(flux),
    uncertainty: (MAG_ERROR_FACTOR * error) / flux,
  };
}

export function binnedPhotometryMagnitude(
  flux: number,
  error: number,
  zeroPoint: number,
  detectionThreshold: number,
) {
  return flux > 0 && flux / error >= detectionThreshold
    ? fluxToMagnitude(flux, error, zeroPoint)
    : null;
}

export function binPhotometryInTime<T extends { mjd: number }>(
  points: T[],
  widthMinutes: number,
  seriesKey: (point: T) => string,
  measurement: (point: T) => FluxMeasurement,
  makePoint: (
    first: T,
    mjd: number,
    flux: number,
    error: number,
    count: number,
  ) => T,
): T[] {
  if (!Number.isFinite(widthMinutes) || widthMinutes <= 0) return points;

  type BinMember = FluxMeasurement & { point: T };
  const bins = new Map<string, [BinMember, ...BinMember[]]>();
  const result: T[] = [];
  for (const point of points) {
    const { flux, error } = measurement(point);
    if (!Number.isFinite(flux) || !Number.isFinite(error) || error <= 0) {
      result.push(point);
      continue;
    }
    const index = Math.floor((point.mjd * MINUTES_PER_DAY) / widthMinutes);
    if (!Number.isSafeInteger(index)) {
      result.push(point);
      continue;
    }
    const key = `${index}/${seriesKey(point)}`;
    const row = { point, flux, error };
    const bin = bins.get(key);
    if (bin) bin.push(row);
    else bins.set(key, [row]);
  }

  for (const bin of bins.values()) {
    const first = bin[0].point;
    if (bin.length === 1) {
      result.push(first);
      continue;
    }
    // Relative weights avoid squaring very large inverse uncertainties.
    const minError = bin.reduce(
      (min, row) => Math.min(min, row.error),
      Infinity,
    );
    let totalWeight = 0;
    let weightedOffset = 0;
    let weightedFlux = 0;
    for (const { point, flux, error } of bin) {
      const weight = (minError / error) ** 2;
      totalWeight += weight;
      weightedOffset += (point.mjd - first.mjd) * weight;
      weightedFlux += flux * weight;
    }
    result.push(
      makePoint(
        first,
        first.mjd + weightedOffset / totalWeight,
        weightedFlux / totalWeight,
        minError / Math.sqrt(totalWeight),
        bin.length,
      ),
    );
  }
  return result.sort((a, b) => a.mjd - b.mjd);
}
