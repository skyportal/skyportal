import {
  DEFAULT_SCIENCE_PRESET,
  DEFAULT_UI_MODE,
  photometryTabToIndex,
  resolveSourceView,
  uiModeAtLeast,
} from "./sourcePresets";

describe("sourcePresets", () => {
  it("defaults to transients and expert mode when preferences are unset", () => {
    const view = resolveSourceView({});
    expect(view.presetId).toBe(DEFAULT_SCIENCE_PRESET);
    expect(view.uiMode).toBe(DEFAULT_UI_MODE);
    expect(view.defaultPhotometryTab).toBe("mag");
    expect(view.autoAdapted).toBe(false);
    expect(view.isUrlOverride).toBe(false);
    expect(view.collapsed.has("forced_photometry")).toBe(true);
    expect(view.collapsed.has("annotations")).toBe(false);
    expect(view.hidden.size).toBe(0);
  });

  it("opens the SED tab and promotes centroid/HR panels in the SED preset", () => {
    const view = resolveSourceView({ userPreset: "sed", uiMode: "expert" });
    expect(view.presetId).toBe("sed");
    expect(view.defaultPhotometryTab).toBe("sed");
    expect(view.leftOrder[0]).toBe("photometry");
    expect(view.rightOrder[0]).toBe("centroid");
    expect(view.rightOrder[1]).toBe("hr_diagram");
    expect(view.collapsed.has("followup")).toBe(true);
  });

  it("auto-adapts moving objects to solar_system when enabled", () => {
    const view = resolveSourceView({
      userPreset: "transients",
      autoAdapt: true,
      isRoid: true,
    });
    expect(view.presetId).toBe("solar_system");
    expect(view.autoAdapted).toBe(true);
    expect(view.defaultPhotometryTab).toBe("solar_system");
    expect(view.hideExtragalacticHeader).toBe(true);
    expect(view.hidden.has("hr_diagram")).toBe(true);
    expect(view.hidden.has("gcn_notes")).toBe(true);
  });

  it("respects autoAdapt=false for moving objects", () => {
    const view = resolveSourceView({
      userPreset: "sed",
      autoAdapt: false,
      isRoid: true,
    });
    expect(view.presetId).toBe("sed");
    expect(view.autoAdapted).toBe(false);
  });

  it("lets a URL ?preset= override both saved preset and auto-adapt", () => {
    const view = resolveSourceView({
      userPreset: "transients",
      urlPreset: "variables",
      autoAdapt: true,
      isRoid: true,
    });
    expect(view.presetId).toBe("variables");
    expect(view.isUrlOverride).toBe(true);
    expect(view.autoAdapted).toBe(false);
    expect(view.defaultPhotometryTab).toBe("period");
  });

  it("falls back to mag tab when solar_system preset is used on a non-moving source", () => {
    const view = resolveSourceView({
      userPreset: "solar_system",
      isRoid: false,
    });
    expect(view.presetId).toBe("solar_system");
    expect(view.defaultPhotometryTab).toBe("mag");
    expect(view.hideExtragalacticHeader).toBe(true);
  });

  it("collapses dense operational panels in guided mode while keeping preset spotlight open", () => {
    const sedGuided = resolveSourceView({
      userPreset: "sed",
      uiMode: "guided",
    });
    expect(sedGuided.collapsed.has("annotations")).toBe(true);
    expect(sedGuided.collapsed.has("followup")).toBe(true);
    expect(sedGuided.collapsed.has("analysis")).toBe(true);
    // Centroid / catalog matches is #1 in SED rightOrder, so Guided keeps it open.
    expect(sedGuided.collapsed.has("centroid")).toBe(false);

    const transientGuided = resolveSourceView({
      userPreset: "transients",
      uiMode: "guided",
    });
    expect(transientGuided.collapsed.has("annotations")).toBe(true);
    expect(transientGuided.collapsed.has("centroid")).toBe(true);
    expect(transientGuided.collapsed.has("classifications")).toBe(false);
  });

  it("keeps core science panels open and collapses operational panels in standard mode", () => {
    const view = resolveSourceView({
      userPreset: "transients",
      uiMode: "standard",
    });
    expect(view.uiMode).toBe("standard");
    expect(view.collapsed.has("annotations")).toBe(false);
    expect(view.collapsed.has("followup")).toBe(false);
    expect(view.collapsed.has("centroid")).toBe(false);
    expect(view.collapsed.has("observing_run")).toBe(true);
    expect(view.collapsed.has("analysis")).toBe(true);
    expect(view.collapsed.has("notifications")).toBe(true);
    expect(uiModeAtLeast("guided", "standard")).toBe(false);
    expect(uiModeAtLeast("standard", "standard")).toBe(true);
    expect(uiModeAtLeast("expert", "standard")).toBe(true);
    expect(uiModeAtLeast("standard", "expert")).toBe(false);
  });

  it("maps photometry tabs to PhotometryPlot tab indices", () => {
    expect(photometryTabToIndex("mag", false)).toBe(0);
    expect(photometryTabToIndex("flux", false)).toBe(1);
    expect(photometryTabToIndex("period", false)).toBe(2);
    expect(photometryTabToIndex("sed", false)).toBe(3);
    expect(photometryTabToIndex("solar_system", true)).toBe(4);
    expect(photometryTabToIndex("solar_system", false)).toBe(0);
  });
});
