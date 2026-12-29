const PHOT_ZP = 23.9; // AB zero point of fluxes in µJy
const DETECTION_SNR = 3;
const ANGSTROM_PER_MICRON = 1e4;
const LIGHT_SPEED_MICRON_PER_S = 2.99792458e14;
const ERG_S_CM2_HZ_PER_MICROJANSKY = 1e-29;

// Fluxes are stored in µJy; these rescale them to the selected display unit.
export const FLUX_UNIT_FACTORS: Record<string, number> = {
  µJy: 1,
  mJy: 1e-3,
  Jy: 1e-6,
};

export type SedMeasurement = {
  obj_id: string;
  mjd: number;
  filter: string;
  instrument_name?: string | null;
  origin?: string | null;
  flux?: number | null;
  fluxerr?: number | null;
  limiting_mag?: number | null;
  zp?: number | null;
  extinction?: number | null;
  altdata?: { frequency_ghz?: number | null } | null;
};

export type SedPoint = {
  obj_id: string;
  instrument: string;
  filter: string;
  origin: string;
  wavelength: number; // µm
  flux: number; // µJy; the upper limit when isLimit
  fluxerr: number; // µJy; 0 when isLimit
  isLimit: boolean;
  count: number;
  mjdMin: number;
  mjdMax: number;
};

export type MjdRange = [number, number];

export const frequencyHz = (wavelength: number) =>
  LIGHT_SPEED_MICRON_PER_S / wavelength;

// νFν in erg/s/cm² of a flux density in µJy at a wavelength in µm.
export const nuFnu = (flux: number, wavelength: number) =>
  flux * ERG_S_CM2_HZ_PER_MICROJANSKY * frequencyHz(wavelength);

// Radio points can carry the exact frequency observed inside their band.
const bandOf = ({ altdata, filter }: SedMeasurement) =>
  altdata?.frequency_ghz ? `${altdata.frequency_ghz}GHz` : filter;

const wavelengthOf = (
  { altdata, filter }: SedMeasurement,
  wavelengths: Record<string, number | null>,
) =>
  altdata?.frequency_ghz
    ? LIGHT_SPEED_MICRON_PER_S / (altdata.frequency_ghz * 1e9)
    : (wavelengths[filter] ?? 0) / ANGSTROM_PER_MICRON;

const isMeasured = (point: SedMeasurement) =>
  Number.isFinite(point.flux ?? NaN) && (point.fluxerr ?? 0) > 0;

// One point per object, instrument, filter and origin: the inverse-variance
// mean of its fluxes, or an upper limit where that mean is not a detection.
export function buildSed(
  measurements: SedMeasurement[],
  wavelengths: Record<string, number | null>, // Å, by filter
  {
    mjdRange = null,
    correctExtinction = false,
  }: { mjdRange?: MjdRange | null; correctExtinction?: boolean } = {},
): SedPoint[] {
  const series = new Map<string, SedMeasurement[]>();
  for (const point of measurements) {
    if (!wavelengthOf(point, wavelengths)) continue;
    if (mjdRange && (point.mjd < mjdRange[0] || point.mjd > mjdRange[1])) {
      continue;
    }
    const key = [
      point.obj_id,
      point.instrument_name,
      bandOf(point),
      point.origin,
    ].join("\n");
    const members = series.get(key);
    if (members) members.push(point);
    else series.set(key, [point]);
  }

  const sed: SedPoint[] = [];
  for (const members of series.values()) {
    const scale = (point: SedMeasurement) =>
      correctExtinction ? 10 ** (0.4 * (point.extinction ?? 0)) : 1;
    let used = members.filter(isMeasured);
    let flux: number;
    let fluxerr = 0;
    let isLimit = false;
    if (used.length > 0) {
      let weights = 0;
      let weighted = 0;
      for (const point of used) {
        const weight = (point.fluxerr! * scale(point)) ** -2;
        weights += weight;
        weighted += weight * point.flux! * scale(point);
      }
      flux = weighted / weights;
      fluxerr = 1 / Math.sqrt(weights);
      if (flux < DETECTION_SNR * fluxerr) {
        flux = Math.max(flux, 0) + DETECTION_SNR * fluxerr;
        fluxerr = 0;
        isLimit = true;
      }
    } else {
      used = members.filter((point) =>
        Number.isFinite(point.limiting_mag ?? NaN),
      );
      if (used.length === 0) continue;
      // zp is on the system of the limit, so this is µJy for Vega limits too.
      flux = Math.min(
        ...used.map(
          (point) =>
            10 ** (-0.4 * (point.limiting_mag! - (point.zp ?? PHOT_ZP))) *
            scale(point),
        ),
      );
      isLimit = true;
    }
    const first = used[0]!;
    const mjds = used.map((point) => point.mjd);
    sed.push({
      obj_id: first.obj_id,
      instrument: first.instrument_name || "Unknown",
      filter: bandOf(first),
      origin: first.origin && first.origin !== "None" ? first.origin : "",
      wavelength: wavelengthOf(first, wavelengths),
      flux,
      fluxerr,
      isLimit,
      count: used.length,
      mjdMin: Math.min(...mjds),
      mjdMax: Math.max(...mjds),
    });
  }
  return sed.sort((a, b) => a.wavelength - b.wavelength);
}

// Centre of the window of this width that holds the most filters.
export function bestSampledMjd(
  measurements: SedMeasurement[],
  widthDays: number,
): number | null {
  const points = measurements.filter(isMeasured).sort((a, b) => a.mjd - b.mjd);
  const inWindow = new Map<string, number>();
  let best: { filters: number; mjd: number } | null = null;
  let start = 0;
  for (const point of points) {
    const band = bandOf(point);
    inWindow.set(band, (inWindow.get(band) ?? 0) + 1);
    while (point.mjd - points[start]!.mjd > widthDays) {
      const first = bandOf(points[start]!);
      const left = inWindow.get(first)! - 1;
      if (left) inWindow.set(first, left);
      else inWindow.delete(first);
      start += 1;
    }
    if (!best || inWindow.size > best.filters) {
      best = {
        filters: inWindow.size,
        mjd: (points[start]!.mjd + point.mjd) / 2,
      };
    }
  }
  return best?.mjd ?? null;
}
