export type UiMode = "guided" | "standard" | "expert";

export const UI_MODE_OPTIONS: readonly {
  value: UiMode;
  label: string;
  tooltip: string;
}[] = [
  {
    value: "guided",
    label: "Guided",
    tooltip:
      "Guided mode: cleaner header, simplified plot toolbar, and operational panels collapsed",
  },
  {
    value: "standard",
    label: "Standard",
    tooltip:
      "Standard mode: everyday science view with core plots and panels open, admin/operational clutter tucked away",
  },
  {
    value: "expert",
    label: "Expert",
    tooltip:
      "Expert mode: all controls, full plot toolbar, and dense metadata expanded",
  },
];

export const UI_MODE_LEVEL: Record<UiMode, number> = {
  guided: 0,
  standard: 1,
  expert: 2,
};

export function uiModeAtLeast(mode: UiMode, minimum: UiMode): boolean {
  return UI_MODE_LEVEL[mode] >= UI_MODE_LEVEL[minimum];
}

export type SciencePresetId =
  "transients" | "sed" | "solar_system" | "variables";

export type PhotometryTabName =
  "mag" | "flux" | "period" | "sed" | "solar_system";

export type SourceSectionId =
  | "surveys"
  | "photometry"
  | "epoch_astrometry"
  | "spectroscopy"
  | "followup"
  | "forced_photometry"
  | "observing_run"
  | "analysis"
  | "annotations"
  | "gcn_notes"
  | "comments"
  | "classifications"
  | "centroid"
  | "similar_objects"
  | "hr_diagram"
  | "notifications";

export interface SciencePreset {
  id: SciencePresetId;
  label: string;
  shortLabel: string;
  description: string;
  defaultPhotometryTab: PhotometryTabName;
  leftOrder: SourceSectionId[];
  rightOrder: SourceSectionId[];
  collapsed: SourceSectionId[];
  hidden: SourceSectionId[];
  hideExtragalacticHeader?: boolean;
  /** Home page widgets hidden by default when the user has not saved a custom layout. */
  homeHiddenWidgets?: string[];
}

export const DEFAULT_SCIENCE_PRESET: SciencePresetId = "transients";
export const DEFAULT_UI_MODE: UiMode = "expert";

export const SCIENCE_PRESET_ORDER: readonly SciencePresetId[] = [
  "transients",
  "sed",
  "solar_system",
  "variables",
];

export const SCIENCE_PRESETS: Record<SciencePresetId, SciencePreset> = {
  transients: {
    id: "transients",
    label: "Transients",
    shortLabel: "Transients",
    description:
      "Time-series light curves, spectroscopy, follow-up requests, and classifications.",
    defaultPhotometryTab: "mag",
    leftOrder: [
      "surveys",
      "photometry",
      "epoch_astrometry",
      "spectroscopy",
      "followup",
      "forced_photometry",
      "observing_run",
      "analysis",
    ],
    rightOrder: [
      "annotations",
      "gcn_notes",
      "comments",
      "classifications",
      "centroid",
      "similar_objects",
      "hr_diagram",
      "notifications",
    ],
    collapsed: ["forced_photometry"],
    hidden: [],
  },
  sed: {
    id: "sed",
    label: "Multi-λ / SED",
    shortLabel: "SED",
    description:
      "Spectral energy distribution, multi-band flux, X-ray data, and catalog cross-matches up front.",
    defaultPhotometryTab: "sed",
    leftOrder: [
      "photometry",
      "spectroscopy",
      "surveys",
      "analysis",
      "followup",
      "forced_photometry",
      "observing_run",
      "epoch_astrometry",
    ],
    rightOrder: [
      "centroid",
      "hr_diagram",
      "annotations",
      "classifications",
      "comments",
      "similar_objects",
      "gcn_notes",
      "notifications",
    ],
    collapsed: [
      "followup",
      "forced_photometry",
      "observing_run",
      "notifications",
    ],
    hidden: [],
  },
  solar_system: {
    id: "solar_system",
    label: "Solar System",
    shortLabel: "Solar System",
    description:
      "Geometry-corrected light curves, phase curves, epoch astrometry, and MPC links; hides extragalactic panels.",
    defaultPhotometryTab: "solar_system",
    leftOrder: [
      "photometry",
      "epoch_astrometry",
      "surveys",
      "followup",
      "observing_run",
      "forced_photometry",
      "spectroscopy",
      "analysis",
    ],
    rightOrder: [
      "centroid",
      "annotations",
      "comments",
      "classifications",
      "notifications",
    ],
    collapsed: ["spectroscopy", "forced_photometry", "analysis"],
    hidden: ["hr_diagram", "gcn_notes", "similar_objects"],
    hideExtragalacticHeader: true,
    homeHiddenWidgets: ["RecentGcnEvents"],
  },
  variables: {
    id: "variables",
    label: "Variable Stars",
    shortLabel: "Variables",
    description:
      "Phase-folded light curves, HR diagram, periodograms, and stellar catalog cross-matches.",
    defaultPhotometryTab: "period",
    leftOrder: [
      "photometry",
      "spectroscopy",
      "surveys",
      "analysis",
      "followup",
      "forced_photometry",
      "observing_run",
      "epoch_astrometry",
    ],
    rightOrder: [
      "hr_diagram",
      "centroid",
      "classifications",
      "annotations",
      "comments",
      "similar_objects",
      "gcn_notes",
      "notifications",
    ],
    collapsed: ["followup", "forced_photometry", "observing_run", "gcn_notes"],
    hidden: [],
    homeHiddenWidgets: ["RecentGcnEvents"],
  },
};

/**
 * Sections collapsed by default in Guided mode unless promoted to the top of
 * the active preset's right column.
 */
const GUIDED_COLLAPSED_SECTIONS: readonly SourceSectionId[] = [
  "annotations",
  "followup",
  "forced_photometry",
  "observing_run",
  "analysis",
  "centroid",
  "similar_objects",
  "notifications",
];

/**
 * Operational / secondary panels collapsed by default in Standard mode while
 * keeping core science panels (photometry, spectroscopy, annotations,
 * classifications, centroid, HR diagram, follow-up) open.
 */
const STANDARD_COLLAPSED_SECTIONS: readonly SourceSectionId[] = [
  "forced_photometry",
  "observing_run",
  "analysis",
  "similar_objects",
  "notifications",
];

/** Widgets hidden on an uncustomized Home Page in Guided mode. */
export const GUIDED_HOME_HIDDEN_WIDGETS: readonly string[] = [
  "WeatherWidget",
  "TopSavers",
  "RecentGcnEvents",
  "PaperCorner",
];

/** Widgets hidden on an uncustomized Home Page in Standard mode. */
export const STANDARD_HOME_HIDDEN_WIDGETS: readonly string[] = [
  "WeatherWidget",
  "TopSavers",
];

export function isValidSciencePreset(value: unknown): value is SciencePresetId {
  return (
    typeof value === "string" &&
    Object.prototype.hasOwnProperty.call(SCIENCE_PRESETS, value)
  );
}

export function isValidUiMode(value: unknown): value is UiMode {
  return value === "guided" || value === "standard" || value === "expert";
}

export function photometryTabToIndex(
  tab: PhotometryTabName | undefined,
  isRoid: boolean,
): number {
  switch (tab) {
    case "flux":
      return 1;
    case "period":
      return 2;
    case "sed":
      return 3;
    case "solar_system":
      return isRoid ? 4 : 0;
    case "mag":
    default:
      return 0;
  }
}

export interface ResolveSourceViewInput {
  userPreset?: unknown;
  urlPreset?: string | null;
  uiMode?: unknown;
  autoAdapt?: boolean;
  isRoid?: boolean;
}

export interface ResolvedSourceView {
  presetId: SciencePresetId;
  preset: SciencePreset;
  uiMode: UiMode;
  autoAdapted: boolean;
  isUrlOverride: boolean;
  defaultPhotometryTab: PhotometryTabName;
  leftOrder: SourceSectionId[];
  rightOrder: SourceSectionId[];
  collapsed: Set<SourceSectionId>;
  hidden: Set<SourceSectionId>;
  hideExtragalacticHeader: boolean;
}

export function resolveSourceView({
  userPreset,
  urlPreset,
  uiMode,
  autoAdapt = true,
  isRoid = false,
}: ResolveSourceViewInput): ResolvedSourceView {
  const resolvedMode: UiMode = isValidUiMode(uiMode) ? uiMode : DEFAULT_UI_MODE;
  const savedPreset: SciencePresetId = isValidSciencePreset(userPreset)
    ? userPreset
    : DEFAULT_SCIENCE_PRESET;

  let presetId: SciencePresetId = savedPreset;
  let autoAdapted = false;
  let isUrlOverride = false;

  if (isValidSciencePreset(urlPreset)) {
    presetId = urlPreset;
    isUrlOverride = true;
  } else if (autoAdapt && isRoid && savedPreset !== "solar_system") {
    presetId = "solar_system";
    autoAdapted = true;
  }

  const preset = SCIENCE_PRESETS[presetId];
  const hidden = new Set<SourceSectionId>(preset.hidden);
  const collapsed = new Set<SourceSectionId>(preset.collapsed);

  if (resolvedMode === "guided") {
    const featuredRight = preset.rightOrder.find((id) => !hidden.has(id));
    for (const sectionId of GUIDED_COLLAPSED_SECTIONS) {
      // Keep the preset's #1 right-column spotlight open (e.g. Centroid/Catalogs
      // in SED & Solar System, HR Diagram in Variables), unless it's raw annotations.
      if (sectionId === featuredRight && sectionId !== "annotations") {
        continue;
      }
      collapsed.add(sectionId);
    }
  } else if (resolvedMode === "standard") {
    for (const sectionId of STANDARD_COLLAPSED_SECTIONS) {
      collapsed.add(sectionId);
    }
  }

  const defaultPhotometryTab: PhotometryTabName =
    preset.defaultPhotometryTab === "solar_system" && !isRoid
      ? "mag"
      : preset.defaultPhotometryTab;

  return {
    presetId,
    preset,
    uiMode: resolvedMode,
    autoAdapted,
    isUrlOverride,
    defaultPhotometryTab,
    leftOrder: preset.leftOrder.filter((id) => !hidden.has(id)),
    rightOrder: preset.rightOrder.filter((id) => !hidden.has(id)),
    collapsed,
    hidden,
    hideExtragalacticHeader: Boolean(preset.hideExtragalacticHeader || isRoid),
  };
}
