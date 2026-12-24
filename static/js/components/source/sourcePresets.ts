export type UiMode = "guided" | "standard" | "expert";

export const UI_MODE_OPTIONS: readonly { value: UiMode; label: string }[] = [
  { value: "guided", label: "Guided" },
  { value: "standard", label: "Standard" },
  { value: "expert", label: "Expert" },
];

export type SciencePresetId =
  "transients" | "sed" | "solar_system" | "variables";

export type PhotometryTabName =
  "mag" | "flux" | "period" | "sed" | "solar_system";

export type SourceSectionId =
  | "surveys"
  | "cutouts"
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
  defaultPhotometryTab: PhotometryTabName;
  /** Cutouts stay in the header card unless listed here. */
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

const SCIENCE_PRESET_ORDER: readonly SciencePresetId[] = [
  "transients",
  "sed",
  "solar_system",
  "variables",
];

export const SCIENCE_PRESETS: Record<SciencePresetId, SciencePreset> = {
  transients: {
    id: "transients",
    label: "Transients",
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
    label: "SED",
    defaultPhotometryTab: "sed",
    leftOrder: [
      "photometry",
      "cutouts",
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
    defaultPhotometryTab: "solar_system",
    leftOrder: [
      "photometry",
      "cutouts",
      "epoch_astrometry",
      "followup",
      "observing_run",
      "surveys",
      "spectroscopy",
      "analysis",
    ],
    rightOrder: ["annotations", "comments", "classifications", "notifications"],
    collapsed: ["spectroscopy", "analysis"],
    // The centroid plot and forced photometry need a fixed position.
    hidden: [
      "centroid",
      "forced_photometry",
      "hr_diagram",
      "gcn_notes",
      "similar_objects",
    ],
    hideExtragalacticHeader: true,
    homeHiddenWidgets: ["RecentGcnEvents"],
  },
  variables: {
    id: "variables",
    label: "Variable Stars",
    defaultPhotometryTab: "period",
    leftOrder: [
      "photometry",
      "cutouts",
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

export const SCIENCE_PRESET_OPTIONS = SCIENCE_PRESET_ORDER.map((id) => ({
  value: id,
  label: SCIENCE_PRESETS[id].label,
}));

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

  if (isValidSciencePreset(urlPreset)) {
    presetId = urlPreset;
  } else if (autoAdapt && isRoid) {
    presetId = "solar_system";
  }

  const preset = SCIENCE_PRESETS[presetId];
  const hidden = new Set<SourceSectionId>(preset.hidden);
  const collapsed = new Set<SourceSectionId>(preset.collapsed);

  if (resolvedMode === "guided") {
    const featuredRight = preset.rightOrder.find((id) => !hidden.has(id));
    for (const sectionId of GUIDED_COLLAPSED_SECTIONS) {
      // Keep the preset's #1 right-column spotlight open (e.g. Centroid/Catalogs
      // in SED, HR Diagram in Variables), unless it's raw annotations.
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
    defaultPhotometryTab,
    leftOrder: preset.leftOrder.filter((id) => !hidden.has(id)),
    rightOrder: preset.rightOrder.filter((id) => !hidden.has(id)),
    collapsed,
    hidden,
    hideExtragalacticHeader: Boolean(preset.hideExtragalacticHeader || isRoid),
  };
}
