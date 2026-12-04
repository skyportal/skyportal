export type OriginCategory =
  "marshal" | "broker" | "alert" | "survey" | "custom";

export interface OriginSuggestion {
  label: string;
  category: Exclude<OriginCategory, "custom">;
  group: string;
}

export const KNOWN_ORIGIN_SUGGESTIONS: OriginSuggestion[] = [
  // Marshals, TOMs & sharing platforms
  { label: "Astro-COLIBRI", category: "marshal", group: "Marshals & TOMs" },
  { label: "YSE-PZ", category: "marshal", group: "Marshals & TOMs" },
  { label: "TOM Toolkit", category: "marshal", group: "Marshals & TOMs" },
  { label: "Hermes", category: "marshal", group: "Marshals & TOMs" },
  { label: "TNS", category: "marshal", group: "Marshals & TOMs" },
  { label: "Treasure Map", category: "marshal", group: "Marshals & TOMs" },
  { label: "Fritz", category: "marshal", group: "Marshals & TOMs" },
  { label: "SkyPortal", category: "marshal", group: "Marshals & TOMs" },

  // Alert brokers
  { label: "BOOM", category: "broker", group: "Alert Brokers" },
  { label: "Babamul", category: "broker", group: "Alert Brokers" },
  { label: "Lasair", category: "broker", group: "Alert Brokers" },
  { label: "Fink", category: "broker", group: "Alert Brokers" },
  { label: "ALeRCE", category: "broker", group: "Alert Brokers" },
  { label: "ANTARES", category: "broker", group: "Alert Brokers" },
  { label: "AMPEL", category: "broker", group: "Alert Brokers" },
  { label: "Pitt-Google", category: "broker", group: "Alert Brokers" },
  { label: "Kowalski", category: "broker", group: "Alert Brokers" },

  // Alerts & circulars
  { label: "GCN", category: "alert", group: "Alerts & Circulars" },
  { label: "ATel", category: "alert", group: "Alerts & Circulars" },
  { label: "GraceDB", category: "alert", group: "Alerts & Circulars" },
  { label: "SCiMMA", category: "alert", group: "Alerts & Circulars" },

  // Surveys & catalogs
  { label: "ZTF", category: "survey", group: "Surveys & Catalogs" },
  { label: "LSST", category: "survey", group: "Surveys & Catalogs" },
  { label: "DECam", category: "survey", group: "Surveys & Catalogs" },
  { label: "WINTER", category: "survey", group: "Surveys & Catalogs" },
  { label: "ATLAS", category: "survey", group: "Surveys & Catalogs" },
  { label: "Pan-STARRS", category: "survey", group: "Surveys & Catalogs" },
  { label: "ASAS-SN", category: "survey", group: "Surveys & Catalogs" },
  { label: "Gaia", category: "survey", group: "Surveys & Catalogs" },
  { label: "SIMBAD", category: "survey", group: "Surveys & Catalogs" },
];

export const ORIGIN_CATEGORY_LABELS: Record<OriginCategory, string> = {
  marshal: "Marshal / TOM",
  broker: "Alert Broker",
  alert: "Alert / Circular",
  survey: "Survey / Catalog",
  custom: "Origin",
};

const MARSHAL_PATTERNS = [
  "astro-colibri",
  "astrocolibri",
  "colibri",
  "yse-pz",
  "ysepz",
  "tom toolkit",
  "tom-toolkit",
  "hermes",
  "tns",
  "transient name server",
  "treasure map",
  "treasuremap",
  "fritz",
  "skyportal",
  "marshal",
];

const BROKER_PATTERNS = [
  "boom",
  "babamul",
  "lasair",
  "fink",
  "alerce",
  "antares",
  "ampel",
  "pitt-google",
  "pittgoogle",
  "kowalski",
];

const ALERT_PATTERNS = [
  "gcn",
  "atel",
  "gracedb",
  "scimma",
  "hopskotch",
  "voevent",
];

const SURVEY_PATTERNS = [
  "ztf",
  "lsst",
  "rubin",
  "decam",
  "winter",
  "atlas",
  "pan-starrs",
  "ps1",
  "asas-sn",
  "asassn",
  "gaia",
  "simbad",
  "argus",
  "askap",
  "tess",
  "swift",
];

export function classifyOrigin(origin: string): {
  category: OriginCategory;
  categoryLabel: string;
} {
  const normalized = origin.trim().toLowerCase();
  let category: OriginCategory = "custom";

  if (
    MARSHAL_PATTERNS.some((p) => normalized.includes(p)) ||
    /\btom\b/.test(normalized)
  ) {
    category = "marshal";
  } else if (BROKER_PATTERNS.some((p) => normalized.includes(p))) {
    category = "broker";
  } else if (ALERT_PATTERNS.some((p) => normalized.includes(p))) {
    category = "alert";
  } else if (SURVEY_PATTERNS.some((p) => normalized.includes(p))) {
    category = "survey";
  }

  return {
    category,
    categoryLabel: ORIGIN_CATEGORY_LABELS[category],
  };
}

export interface FoundByEntry {
  broker: string;
  filter?: string | null;
  url?: string | null;
  filter_id?: number | null;
  broker_id?: number | null;
}

export interface CandidateFilterRecord {
  filter?: {
    id?: number | null;
    name?: string | null;
    stream_id?: number | null;
    broker_id?: number | null;
  } | null;
}

export interface StreamSummary {
  readonly id?: number | null;
  readonly name?: string | null;
}

export interface OriginCreditItem {
  key: string;
  provider: string;
  filter: string | null;
  url: string | null;
  filterId: number | null;
  brokerId: number | null;
  kind: "broker" | "stream";
}

/**
 * Combine broker-attributed `found_by` credits with any non-broker passing
 * candidate filters (e.g., stream-only / legacy filters) into one deduplicated
 * list for display.
 */
export function deriveOriginCredits(
  foundBy: readonly FoundByEntry[] | null | undefined,
  candidates: readonly CandidateFilterRecord[] | null | undefined,
  streams: readonly StreamSummary[] | null | undefined = [],
): OriginCreditItem[] {
  const items: OriginCreditItem[] = [];
  const seen = new Set<string>();
  const creditedFilterIds = new Set<number>();

  for (const credit of foundBy ?? []) {
    if (!credit?.broker) continue;
    const filterName = credit.filter ?? null;
    const dedupKey = `broker:${credit.broker.toLowerCase()}:${(filterName ?? "").toLowerCase()}`;
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);
    if (credit.filter_id != null) {
      creditedFilterIds.add(credit.filter_id);
    }
    items.push({
      key: `${dedupKey}:${credit.filter_id ?? ""}`,
      provider: credit.broker,
      filter: filterName,
      url: credit.url ?? null,
      filterId: credit.filter_id ?? null,
      brokerId: credit.broker_id ?? null,
      kind: "broker",
    });
  }

  const streamNameById = new Map<number, string>();
  for (const s of streams ?? []) {
    if (s?.id != null && s.name) {
      streamNameById.set(s.id, s.name);
    }
  }

  for (const cand of candidates ?? []) {
    const f = cand?.filter;
    if (!f) continue;
    if (f.id != null && creditedFilterIds.has(f.id)) continue;
    if (f.broker_id != null) continue;
    const streamName =
      f.stream_id != null ? (streamNameById.get(f.stream_id) ?? null) : null;
    const filterName = f.name ?? null;
    if (!streamName && !filterName) continue;
    const provider = streamName ?? "Filter";
    const dedupKey = `stream:${provider.toLowerCase()}:${(filterName ?? "").toLowerCase()}`;
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);
    if (f.id != null) {
      creditedFilterIds.add(f.id);
    }
    items.push({
      key: `${dedupKey}:${f.id ?? ""}`,
      provider,
      filter: streamName ? filterName : null,
      url: null,
      filterId: f.id ?? null,
      brokerId: null,
      kind: "stream",
    });
  }

  return items;
}
