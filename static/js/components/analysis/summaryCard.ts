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
  | { type: "text"; text: string; level: Level }
  | { type: "plot"; index: number; caption?: string | undefined }
  | {
      type: "bars";
      title?: string | undefined;
      items: { name: string; value: number; highlight: boolean }[];
      max: number;
    }
  | {
      type: "heatmap";
      title?: string | undefined;
      rows: string[];
      columns: string[];
      values: (number | null)[][];
      max: number;
      xLabel?: string | undefined;
      showValues: boolean;
    }
  | {
      type: "curves";
      title?: string | undefined;
      xLabel?: string | undefined;
      yLabel?: string | undefined;
      yReversed: boolean;
      series: CurveSeries[];
      vlines: { x: number; label?: string | undefined }[];
      note?: string | undefined;
    };

export interface CurveSeries {
  name?: string | undefined;
  color?: string | undefined;
  mode: "points" | "line";
  dash: boolean;
  x: number[];
  y: number[];
  yErr?: number[] | undefined;
  // Band around the curve, e.g. a 68% interval.
  lower?: number[] | undefined;
  upper?: number[] | undefined;
}

// Blocks that make up the report of a card; the others stay visible when it is closed.
export const REPORT_BLOCKS: CardBlock["type"][] = [
  "curves",
  "bars",
  "heatmap",
  "plot",
];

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
const MAX_SERIES = 24;
const MAX_POINTS = 2000;
const MAX_COLUMNS = 80;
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

const strings = (raw: unknown, limit: number): string[] =>
  (Array.isArray(raw) ? raw : []).slice(0, limit).map((c) => text(c) ?? "");

// Points of a series: rows where x and y are numbers, thinned to MAX_POINTS.
const parseSeries = (raw: unknown): CurveSeries | null => {
  if (!isObject(raw) || !Array.isArray(raw.x) || !Array.isArray(raw.y))
    return null;
  const { x, y } = raw;
  const keep: number[] = [];
  for (let i = 0; i < Math.min(x.length, y.length); i += 1)
    if (num(x[i]) !== undefined && num(y[i]) !== undefined) keep.push(i);
  if (!keep.length) return null;
  const step = Math.ceil(keep.length / MAX_POINTS);
  const rows = keep.filter((_, i) => i % step === 0);
  // An optional column is kept only when every point has it.
  const column = (values: unknown): number[] | undefined => {
    if (!Array.isArray(values)) return undefined;
    const picked = rows.map((i) => num(values[i]));
    return picked.every((v) => v !== undefined)
      ? (picked as number[])
      : undefined;
  };
  const lower = column(raw.lower);
  const upper = column(raw.upper);
  return {
    name: text(raw.name),
    color:
      typeof raw.color === "string" && /^#[0-9a-fA-F]{6}$/.test(raw.color)
        ? raw.color
        : undefined,
    mode: raw.mode === "line" ? "line" : "points",
    dash: raw.dash === true,
    x: rows.map((i) => x[i]),
    y: rows.map((i) => y[i]),
    yErr: column(raw.y_err),
    lower: lower && upper ? lower : undefined,
    upper: lower && upper ? upper : undefined,
  };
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
    case "plot": {
      const index = num(raw.index) ?? 0;
      return Number.isInteger(index) && index >= 0
        ? { type: "plot", index, caption: text(raw.caption) }
        : null;
    }
    case "bars": {
      const items = (Array.isArray(raw.items) ? raw.items : [])
        .flatMap((b: any) => {
          const name = text(b?.name);
          const value = num(b?.value);
          return name && value !== undefined && value >= 0
            ? [{ name, value, highlight: b.highlight === true }]
            : [];
        })
        .slice(0, MAX_ITEMS);
      if (!items.length) return null;
      const top = Math.max(...items.map((b: { value: number }) => b.value));
      return { type: "bars", title, items, max: num(raw.max) ?? (top || 1) };
    }
    case "heatmap": {
      const columns = strings(raw.columns, MAX_COLUMNS);
      const rows = strings(raw.rows, MAX_ITEMS);
      const grid = Array.isArray(raw.values) ? raw.values : [];
      if (!rows.length || !columns.length || grid.length < rows.length)
        return null;
      const values = rows.map((_, r) =>
        columns.map((_c, c) => num(grid[r]?.[c]) ?? null),
      );
      const top = Math.max(0, ...values.flat().map((v) => v ?? 0));
      return {
        type: "heatmap",
        title,
        rows,
        columns,
        values,
        max: num(raw.max) ?? (top || 1),
        xLabel: text(raw.x_label),
        showValues: raw.show_values === true,
      };
    }
    case "curves": {
      const series = (Array.isArray(raw.series) ? raw.series : [])
        .slice(0, MAX_SERIES)
        .flatMap((c: unknown) => parseSeries(c) ?? []);
      if (!series.length) return null;
      const vlines = (Array.isArray(raw.vlines) ? raw.vlines : [])
        .flatMap((v: any) => {
          const x = num(v?.x);
          return x !== undefined ? [{ x, label: text(v.label) }] : [];
        })
        .slice(0, 8);
      return {
        type: "curves",
        title,
        xLabel: text(raw.x_label),
        yLabel: text(raw.y_label),
        yReversed: raw.y_reversed === true,
        series,
        vlines,
        note: text(raw.note),
      };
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

const CURVE_COLORS = ["#457b9d", "#e63946", "#f4a261", "#2a9d8f", "#6d597a"];

// Plotly traces and layout of a `curves` block.
export const curveFigure = (
  block: Extract<CardBlock, { type: "curves" }>,
): { data: any[]; layout: any } => {
  const data = block.series.flatMap((s, i) => {
    const color = s.color ?? CURVE_COLORS[i % CURVE_COLORS.length];
    const band =
      s.lower && s.upper
        ? [
            {
              x: [...s.x, ...[...s.x].reverse()],
              y: [...s.upper, ...[...s.lower].reverse()],
              type: "scatter",
              mode: "lines",
              fill: "toself",
              fillcolor: `${color}24`,
              line: { width: 0 },
              hoverinfo: "skip",
              showlegend: false,
            },
          ]
        : [];
    return [
      ...band,
      {
        x: s.x,
        y: s.y,
        type: "scatter",
        mode: s.mode === "line" ? "lines" : "markers",
        name: s.name ?? "",
        showlegend: Boolean(s.name),
        line: { color, width: 1.3, dash: s.dash ? "dash" : "solid" },
        marker: { color, size: 6 },
        ...(s.yErr
          ? {
              error_y: {
                type: "data",
                array: s.yErr,
                color,
                thickness: 1,
                width: 0,
              },
            }
          : {}),
      },
    ];
  });
  return {
    data,
    layout: {
      autosize: true,
      height: 380,
      margin: { l: 55, r: 10, t: 10, b: 45 },
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      legend: { orientation: "h", x: 1, xanchor: "right", y: 1 },
      xaxis: { title: { text: block.xLabel ?? "" }, zeroline: false },
      yaxis: {
        title: { text: block.yLabel ?? "" },
        zeroline: false,
        autorange: block.yReversed ? "reversed" : true,
      },
      shapes: block.vlines.map((v) => ({
        type: "line",
        x0: v.x,
        x1: v.x,
        yref: "paper",
        y0: 0,
        y1: 1,
        line: { color: "#6b7280", width: 1, dash: "dot" },
      })),
      annotations: block.vlines
        .filter((v) => v.label)
        .map((v) => ({
          x: v.x,
          yref: "paper",
          y: 1,
          text: v.label,
          showarrow: false,
          xanchor: "left",
          font: { size: 10 },
        })),
    },
  };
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
