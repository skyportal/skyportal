// The `summary_card` contract of an analysis (doc/analysis.md): parsing and selection of
// the runs to show.

export type Level = "default" | "info" | "success" | "warning" | "error";

export interface CardScore {
  name: string;
  score: number;
  hint?: string;
}

export interface CardPrediction {
  label: string | null;
  probability?: number | undefined;
  // Name of the class on a SkyPortal taxonomy, used to compare services.
  classification?: string | undefined;
  set?: string[] | undefined;
  coverage?: number | undefined;
  note?: string | undefined;
}

export type CardBlock =
  | { type: "scores"; title?: string | undefined; scores: CardScore[] }
  | {
      type: "flags";
      items: { label: string; level: Level; hint?: string | undefined }[];
    }
  | {
      type: "meter";
      title?: string | undefined;
      value: number;
      min: number;
      max: number;
      log: boolean;
      marks: { value: number; label: string }[];
      level: Level;
      caption?: string | undefined;
    }
  | {
      type: "table";
      title?: string | undefined;
      columns: string[];
      rows: string[][];
    }
  | { type: "text"; text: string; level: Level };

export interface SummaryCard {
  version: number;
  title: string;
  subtitle?: string | undefined;
  alert?: { text: string; level: Level } | undefined;
  prediction?: CardPrediction | undefined;
  blocks: CardBlock[];
}

const MAX_TEXT = 300;
const MAX_BLOCKS = 12;
const MAX_ITEMS = 30;
const LEVELS: Level[] = ["default", "info", "success", "warning", "error"];

// Narrowed to `any`: the fields of an untrusted card are read one by one below.
const isObject = (x: unknown): x is any =>
  typeof x === "object" && x !== null && !Array.isArray(x);

const text = (x: unknown): string | undefined =>
  typeof x === "string" && x.trim()
    ? x.trim().slice(0, MAX_TEXT)
    : typeof x === "number" && Number.isFinite(x)
      ? String(x)
      : undefined;

const level = (x: unknown): Level =>
  LEVELS.includes(x as Level) ? (x as Level) : "default";

const num = (x: unknown): number | undefined =>
  typeof x === "number" && Number.isFinite(x) ? x : undefined;

// Scores arrive as {name: score} or [{name, score, hint}].
const parseScores = (raw: unknown): CardScore[] => {
  const entries: any[] = Array.isArray(raw)
    ? raw
    : isObject(raw)
      ? Object.entries(raw).map(([name, score]) => ({ name, score }))
      : [];
  return entries
    .flatMap((e) => {
      const name = text(e?.name);
      const score = num(e?.score);
      const hint = text(e?.hint);
      return name && score !== undefined
        ? [{ name, score, ...(hint ? { hint } : {}) }]
        : [];
    })
    .slice(0, MAX_ITEMS);
};

const parseBlock = (raw: unknown): CardBlock | null => {
  if (!isObject(raw)) return null;
  const title = text(raw.title);
  switch (raw.type) {
    case "scores": {
      const scores = parseScores(raw.scores);
      return scores.length ? { type: "scores", title, scores } : null;
    }
    case "flags": {
      const items = (Array.isArray(raw.items) ? raw.items : [])
        .flatMap((i: any) => {
          const label = text(i?.label);
          return label
            ? [{ label, level: level(i.level), hint: text(i.hint) }]
            : [];
        })
        .slice(0, MAX_ITEMS);
      return items.length ? { type: "flags", items } : null;
    }
    case "meter": {
      const value = num(raw.value);
      const min = num(raw.min);
      const max = num(raw.max);
      const log = raw.log === true;
      if (value === undefined || min === undefined || max === undefined)
        return null;
      if (min === max || (log && (min <= 0 || max <= 0 || value <= 0)))
        return null;
      const marks = (Array.isArray(raw.marks) ? raw.marks : [])
        .flatMap((m: any) => {
          const v = num(m?.value);
          return v !== undefined && (!log || v > 0)
            ? [{ value: v, label: text(m.label) ?? "" }]
            : [];
        })
        .slice(0, 8);
      return {
        type: "meter",
        title,
        value,
        min,
        max,
        log,
        marks,
        level: level(raw.level),
        caption: text(raw.caption),
      };
    }
    case "table": {
      const rows = (Array.isArray(raw.rows) ? raw.rows : [])
        .filter(Array.isArray)
        .map((r: unknown[]) => r.slice(0, 8).map((c) => text(c) ?? ""))
        .slice(0, MAX_ITEMS);
      const columns = (Array.isArray(raw.columns) ? raw.columns : [])
        .slice(0, 8)
        .map((c: unknown) => text(c) ?? "");
      return rows.length ? { type: "table", title, columns, rows } : null;
    }
    case "text": {
      const body = text(raw.text);
      return body
        ? { type: "text", text: body, level: level(raw.level) }
        : null;
    }
    default:
      return null;
  }
};

const parsePrediction = (raw: unknown): CardPrediction | undefined => {
  if (!isObject(raw)) return undefined;
  const set = Array.isArray(raw.set)
    ? raw.set.flatMap((c: unknown) => text(c) ?? []).slice(0, MAX_ITEMS)
    : undefined;
  return {
    label: text(raw.label) ?? null,
    probability: num(raw.probability),
    classification: text(raw.classification),
    set,
    coverage: num(raw.coverage),
    note: text(raw.note),
  };
};

// A card as a service sent it is untrusted: keep what matches the contract, drop the rest.
export const parseSummaryCard = (raw: unknown): SummaryCard | null => {
  if (!isObject(raw)) return null;
  const title = text(raw.title);
  if (!title) return null;
  const blocks = (Array.isArray(raw.blocks) ? raw.blocks : [])
    .slice(0, MAX_BLOCKS)
    .flatMap((b: unknown) => parseBlock(b) ?? []);
  const prediction = parsePrediction(raw.prediction);
  if (!blocks.length && !prediction) return null;
  return {
    version: num(raw.version) ?? 1,
    title,
    subtitle: text(raw.subtitle),
    alert:
      isObject(raw.alert) && text(raw.alert.text)
        ? { text: text(raw.alert.text)!, level: level(raw.alert.level) }
        : undefined,
    prediction,
    blocks,
  };
};

export interface AnalysisRow {
  id: number;
  status?: string | undefined;
  created_at?: string | undefined;
  analysis_service_id?: number | undefined;
  analysis_service_name?: string | undefined;
  summary_card?: unknown | undefined;
}

export interface AnalysisCard<T extends AnalysisRow = AnalysisRow> {
  analysis: T;
  card: SummaryCard;
}

// The latest completed run of each service that returned a card, ordered by service name.
export const latestSummaryCards = <T extends AnalysisRow>(
  analyses: T[] | undefined,
): AnalysisCard<T>[] => {
  const latest = new Map<number | string, AnalysisCard<T>>();
  (analyses ?? []).forEach((analysis) => {
    if (analysis.status !== "completed") return;
    const key = analysis.analysis_service_id ?? analysis.analysis_service_name;
    if (key === undefined) return;
    const shown = latest.get(key);
    if (
      shown &&
      (shown.analysis.created_at ?? "") >= (analysis.created_at ?? "")
    )
      return;
    const card = parseSummaryCard(analysis.summary_card);
    if (card) latest.set(key, { analysis, card });
  });
  return [...latest.values()].sort((a, b) =>
    (a.analysis.analysis_service_name ?? a.card.title).localeCompare(
      b.analysis.analysis_service_name ?? b.card.title,
    ),
  );
};

// Position of a value along a meter, between 0 and 1.
export const meterPosition = (
  value: number,
  min: number,
  max: number,
  log: boolean,
): number => {
  const f = log ? Math.log : (x: number) => x;
  const p = (f(value) - f(min)) / (f(max) - f(min));
  return Math.min(1, Math.max(0, p));
};
