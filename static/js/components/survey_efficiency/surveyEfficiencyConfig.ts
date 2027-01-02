import { useMemo } from "react";
import { useGetAnalysisServicesQuery } from "../../ducks/analysis_services";

export interface EfficiencyModelOption {
  value: string;
  label: string;
  shortLabel: string;
  description: string;
  requiresSurveySim?: boolean;
}

export const EFFICIENCY_MODELS: EfficiencyModelOption[] = [
  {
    value: "kilonova",
    label: "Kilonova (GW170817 / Metzger population)",
    shortLabel: "Kilonova",
    description: "GW170817-like kilonova population",
  },
  {
    value: "fixed_metzger_kn",
    label: "Fixed Metzger Kilonova",
    shortLabel: "Fixed Metzger KN",
    description:
      "Metzger kilonova with custom ejecta mass, velocity, and opacity",
    requiresSurveySim: true,
  },
  {
    value: "linear",
    label: "Linear / Parametric",
    shortLabel: "Linear",
    description: "Constant peak absolute magnitude with linear fade rate",
  },
  {
    value: "afterglow",
    label: "GRB Afterglow",
    shortLabel: "GRB Afterglow",
    description: "Relativistic blastwave afterglow model",
  },
  {
    value: "snia",
    label: "Type Ia Supernova",
    shortLabel: "SN Ia",
    description: "SALT-like Type Ia supernova population",
    requiresSurveySim: true,
  },
  {
    value: "snii",
    label: "Type II Supernova",
    shortLabel: "SN II",
    description: "Core-collapse Type II supernova population",
    requiresSurveySim: true,
  },
  {
    value: "sniib",
    label: "Type IIb Supernova",
    shortLabel: "SN IIb",
    description: "Stripped-envelope Type IIb supernova population",
    requiresSurveySim: true,
  },
  {
    value: "sniax",
    label: "Type Iax Supernova",
    shortLabel: "SN Iax",
    description: "Peculiar Type Iax supernova population",
    requiresSurveySim: true,
  },
  {
    value: "fbot",
    label: "Fast Blue Optical Transient (FBOT)",
    shortLabel: "FBOT",
    description: "Rapidly evolving luminous blue transient",
    requiresSurveySim: true,
  },
  {
    value: "tde",
    label: "Tidal Disruption Event (TDE)",
    shortLabel: "TDE",
    description: "Optical tidal disruption event population",
    requiresSurveySim: true,
  },
  {
    value: "csm",
    label: "CSM-Interacting Supernova",
    shortLabel: "CSM SN",
    description: "Circumstellar-medium-interacting supernova population",
    requiresSurveySim: true,
  },
  {
    value: "cocoon",
    label: "Shock-Cooling Cocoon",
    shortLabel: "Cocoon",
    description: "Jet-driven shock-cooling cocoon emission",
    requiresSurveySim: true,
  },
];

export const SKYMAP_NSIDE_OPTIONS = [32, 64, 128] as const;

export const MAX_INJECTIONS = 100000;

export interface SurveySimSummary {
  backend?: string;
  analysis_id?: number;
  status?: string;
  message?: string;
  n_simulated?: number | null;
  n_in_covered?: number | null;
  n_detected?: number | null;
  efficiency?: number | null;
  prob_2d?: number | null;
  prob_3d?: number | null;
  area_deg2?: number | null;
  n_observations?: number | null;
}

export const isSurveySimService = (svc: any): boolean => {
  if (!svc || svc.enabled === false) return false;
  const haystack = `${svc.name || ""} ${svc.url || ""}`.toLowerCase();
  return (
    haystack.includes("survey_sim") ||
    haystack.includes("survey-sim") ||
    haystack.includes("surveysim")
  );
};

export const useSurveySimService = () => {
  const { data: analysisServices = [], isLoading } =
    useGetAnalysisServicesQuery();

  const surveySimService = useMemo(() => {
    const services = Array.isArray(analysisServices) ? analysisServices : [];
    return services.find(isSurveySimService) ?? null;
  }, [analysisServices]);

  return {
    surveySimService,
    hasSurveySim: Boolean(surveySimService),
    isLoading,
  };
};

export const getAvailableModels = (
  hasSurveySim: boolean,
): EfficiencyModelOption[] =>
  hasSurveySim
    ? EFFICIENCY_MODELS
    : EFFICIENCY_MODELS.filter((m) => !m.requiresSurveySim);

export const formatModelLabel = (modelName?: string | null): string => {
  if (!modelName) return "Unknown";
  const match = EFFICIENCY_MODELS.find(
    (m) => m.value.toLowerCase() === String(modelName).toLowerCase(),
  );
  return match ? match.shortLabel : String(modelName);
};

export const parseSurveySimSummary = (row: any): SurveySimSummary | null => {
  if (!row?.lightcurves) return null;
  let parsed: any = row.lightcurves;
  if (typeof parsed === "string") {
    try {
      parsed = JSON.parse(parsed);
    } catch {
      return null;
    }
  }
  if (parsed && typeof parsed === "object" && parsed.backend === "survey-sim") {
    return parsed as SurveySimSummary;
  }
  return null;
};

export const isSurveySimRow = (row: any): boolean =>
  row?.payload?.backend === "survey-sim" ||
  parseSurveySimSummary(row)?.backend === "survey-sim";

export const getSurveySimAnalysisId = (row: any): number | null => {
  const fromPayload = row?.payload?.survey_sim_analysis_id;
  if (fromPayload != null && Number.isFinite(Number(fromPayload))) {
    return Number(fromPayload);
  }
  const fromSummary = parseSurveySimSummary(row)?.analysis_id;
  if (fromSummary != null && Number.isFinite(Number(fromSummary))) {
    return Number(fromSummary);
  }
  return null;
};

export interface OptionalInjectionParams {
  mej?: number;
  vej?: number;
  kappa?: number;
  mag?: number;
  dmag?: number;
  peak_abs_mag?: number;
  fade_rate_mag_per_day?: number;
  log10_E0?: number;
  min_bands?: number;
  skymap_nside?: number;
}

export const parseOptionalParams = (
  raw: unknown,
): OptionalInjectionParams | null => {
  if (!raw) return null;
  if (typeof raw === "string") {
    try {
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object"
        ? (parsed as OptionalInjectionParams)
        : null;
    } catch {
      return null;
    }
  }
  if (typeof raw === "object") {
    return raw as OptionalInjectionParams;
  }
  return null;
};

export const formatOptionalParams = (
  modelName: string | undefined,
  rawOpts: unknown,
): string => {
  const opts = parseOptionalParams(rawOpts);
  if (!opts) return "";
  const parts: string[] = [];

  if (modelName === "fixed_metzger_kn") {
    if (opts.mej != null) parts.push(`Mej=${opts.mej} M☉`);
    if (opts.vej != null) parts.push(`vej=${opts.vej}c`);
    if (opts.kappa != null) parts.push(`κ=${opts.kappa}`);
  } else if (modelName === "linear") {
    const mag = opts.peak_abs_mag ?? opts.mag;
    const dmag = opts.fade_rate_mag_per_day ?? opts.dmag;
    if (mag != null) parts.push(`M=${mag}`);
    if (dmag != null) parts.push(`dM/dt=${dmag}/d`);
  } else if (modelName === "afterglow") {
    if (opts.log10_E0 != null) parts.push(`log₁₀E₀=${opts.log10_E0}`);
  }

  if (opts.min_bands != null && Number(opts.min_bands) > 1) {
    parts.push(`≥${opts.min_bands} bands`);
  }
  if (opts.skymap_nside != null && Number(opts.skymap_nside) !== 64) {
    parts.push(`nside=${opts.skymap_nside}`);
  }

  return parts.join(" · ");
};

export const formatPayloadSummary = (payload: any): string => {
  if (!payload || typeof payload !== "object") return "";
  const parts: string[] = [];

  const nInj = payload.number_of_injections ?? payload.numberInjections;
  if (nInj != null) parts.push(`${Number(nInj).toLocaleString()} inj`);

  const nDet = payload.number_of_detections ?? payload.numberDetections;
  if (nDet != null) parts.push(`≥${nDet} det`);

  const snr = payload.detection_threshold ?? payload.detectionThreshold;
  if (snr != null) parts.push(`${snr}σ`);

  const maxPhase = payload.maximum_phase ?? payload.maximumPhase;
  const minPhase = payload.minimum_phase ?? payload.minimumPhase;
  if (maxPhase != null) {
    if (minPhase != null && Number(minPhase) > 0) {
      parts.push(`${minPhase}–${maxPhase}d`);
    } else {
      parts.push(`≤${maxPhase}d`);
    }
  }

  const cumprob = payload.localization_cumprob ?? payload.localizationCumprob;
  if (cumprob != null) {
    parts.push(`${Math.round(Number(cumprob) * 100)}% sky`);
  }

  return parts.join(" · ");
};

export const formatPercent = (value: number | null | undefined): string => {
  if (value == null || !Number.isFinite(Number(value))) return "N/A";
  return `${(Number(value) * 100).toFixed(1)}%`;
};

export const getStatusChipProps = (
  status?: string | null,
): {
  label: string;
  color: "success" | "info" | "error" | "default";
  fullText: string;
} => {
  const raw = String(status || "unknown");
  const lower = raw.toLowerCase();
  if (lower === "complete" || lower === "completed") {
    return { label: "Complete", color: "success", fullText: raw };
  }
  if (
    lower === "running" ||
    lower === "queued" ||
    lower === "pending" ||
    lower === "pending submission"
  ) {
    return {
      label: lower === "pending submission" ? "Pending" : "Running",
      color: "info",
      fullText: raw,
    };
  }
  if (lower.startsWith("fail") || lower.includes("error")) {
    return { label: "Failed", color: "error", fullText: raw };
  }
  return { label: raw, color: "default", fullText: raw };
};
