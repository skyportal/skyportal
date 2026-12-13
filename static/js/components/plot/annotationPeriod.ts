// Periods are read in days from a key named "period" in any case or, when an annotation has none,
// from a per-filter key such as "period_f146" or "period_ztfr", whose suffix is a known bandpass.
const PERIOD_KEY = /^period$/i;
const PER_FILTER_PREFIX = "period_";

export interface PeriodAnnotation {
  data?: Record<string, unknown> | null;
  created_at?: string;
  modified?: string;
}

const asPeriod = (value: unknown): number | null => {
  let period = Number.NaN;
  if (typeof value === "number") {
    period = value;
  } else if (typeof value === "string" && value.trim() !== "") {
    period = Number(value);
  }
  return Number.isFinite(period) && period > 0 ? period : null;
};

export const periodFromData = (
  data: Record<string, unknown> | null | undefined,
  bandpasses: readonly string[] = [],
): number | null => {
  const filters = new Set(bandpasses.map((b) => b.toLowerCase()));
  const isPerFilterKey = (key: string) =>
    key.toLowerCase().startsWith(PER_FILTER_PREFIX) &&
    filters.has(key.slice(PER_FILTER_PREFIX.length).toLowerCase());
  const keys = Object.keys(data ?? {}).sort();
  for (const matches of [(k: string) => PERIOD_KEY.test(k), isPerFilterKey]) {
    for (const key of keys.filter(matches)) {
      const period = asPeriod(data?.[key]);
      if (period !== null) {
        return period;
      }
    }
  }
  return null;
};

// The period of the most recently created annotation that has one. Creation time, not modification
// time, so that a bulk edit of older annotations does not override a newer one.
export const findAnnotationPeriod = (
  annotations: PeriodAnnotation[] | null | undefined,
  bandpasses: readonly string[] = [],
): number | null => {
  const time = (a: PeriodAnnotation) =>
    new Date(a.created_at ?? a.modified ?? 0).getTime() || 0;
  // `annotations` may be frozen RTK Query data, so copy before sorting.
  const sorted = [...(annotations ?? [])].sort((a, b) => time(b) - time(a));
  for (const annotation of sorted) {
    const period = periodFromData(annotation.data, bandpasses);
    if (period !== null) {
      return period;
    }
  }
  return null;
};
