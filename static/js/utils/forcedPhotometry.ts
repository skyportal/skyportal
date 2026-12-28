// "fp_reduced" is measured on images without a reference subtracted.
const FORCED_PHOTOMETRY_ORIGINS = ["fp", "alert_fp", "fp_reduced"];

export const isForcedPhotometry = (origin?: string | null) =>
  FORCED_PHOTOMETRY_ORIGINS.includes(origin ?? "");

export default { isForcedPhotometry };
