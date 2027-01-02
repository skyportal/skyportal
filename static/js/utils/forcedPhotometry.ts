// "fp_reduced" is measured on images without a reference subtracted, and
// "fp_stacked" is averaged over several exposures, as is "fp_alert_stack" by the
// survey itself.
const FORCED_PHOTOMETRY_ORIGINS = [
  "fp",
  "alert_fp",
  "fp_reduced",
  "fp_stacked",
  "fp_alert_stack",
];

export const isForcedPhotometry = (origin?: string | null) =>
  FORCED_PHOTOMETRY_ORIGINS.includes(origin ?? "");

export default { isForcedPhotometry };
