export type AnnotationView = "table" | "plot";
export type ExplorerView = AnnotationView | "photometry";

export const EXPLORER_FEATURE = "annotation_explorer";
export const LONG_TE_PRESET = "Long tE events (recent)";

// The view named in the URL; the annotation views need a team with the explorer.
export const explorerView = (
  value: string | null,
  annotations: boolean,
): ExplorerView => {
  if (!annotations || value === "photometry") return "photometry";
  return value === "plot" ? "plot" : "table";
};

export const mjdNow = (now = Date.now()) => now / 86_400_000 + 40_587;

// Built-in filter presets whose columns the team's annotations provide.
export const builtinPresets = (columns: string[]) =>
  ["default.tE", "default.t0"].every((column) => columns.includes(column))
    ? [LONG_TE_PRESET]
    : [];

// Events with tE above 100 days and t0 within the last three years.
export const recentLongTeFilters = (nowMjd: number) => [
  { column: "default.tE", op: ">", value: "100", value2: "" },
  {
    column: "default.t0",
    op: ">=",
    value: (nowMjd - 3 * 365.25).toFixed(1),
    value2: "",
  },
];
