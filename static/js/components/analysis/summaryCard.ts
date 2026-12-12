import {
  findSourceSpectrum,
  formatObservedAt,
  medianAbs,
} from "../plot/modelSpectrumTraces";

// The `summary_card` contract of an analysis (doc/analysis.md): parsing, selection of the
// runs to show, and the comparison of the classes that different services predict.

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
      items: {
        label: string;
        level: Level;
        hint?: string | undefined;
        color?: string | undefined;
      }[];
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
      // the service's own colour for the strip, in place of the colour of the level
      color?: string | undefined;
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
      // text of a cell, in place of its value
      labels?: (string | null)[][] | undefined;
      // colour of the cells: that of the level, or the service's own
      level: Level;
      color?: string | undefined;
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
      // Source data drawn under the series; `spectrum` names the fitted spectrum.
      overlay?: "photometry" | "spectrum" | undefined;
      spectrum?:
        | {
            observed_at?: string | undefined;
            instrument_name?: string | undefined;
          }
        | undefined;
    };

export interface CurveSeries {
  name?: string | undefined;
  color?: string | undefined;
  // Bandpass of a model light curve, to colour the photometry of that filter alike.
  filter?: string | undefined;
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
  alert?:
    { text: string; level: Level; color?: string | undefined } | undefined;
  prediction?: CardPrediction | undefined;
  blocks: CardBlock[];
  // built by SkyPortal for a service that sent no card
  isDefault: boolean;
}

const MAX_TEXT = 300;
const MAX_BLOCKS = 12;
const MAX_ITEMS = 30;
const MAX_SERIES = 24;
const MAX_POINTS = 2000;
const MAX_COLUMNS = 80;
const OVERLAYS = ["photometry", "spectrum"] as const;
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

const hex = (x: unknown): string | undefined =>
  typeof x === "string" && /^#[0-9a-fA-F]{6}$/.test(x) ? x : undefined;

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
    filter: text(raw.filter),
    color: hex(raw.color),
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
            ? [
                {
                  label,
                  level: level(i.level),
                  hint: text(i.hint),
                  color: hex(i.color),
                },
              ]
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
        color: hex(raw.color),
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
        labels: Array.isArray(raw.labels)
          ? rows.map((_, r) =>
              columns.map((_c, c) => text(raw.labels[r]?.[c]) ?? null),
            )
          : undefined,
        level: level(raw.level),
        color: hex(raw.color),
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
        overlay: OVERLAYS.find((o) => o === raw.overlay),
        spectrum: isObject(raw.spectrum)
          ? {
              observed_at: text(raw.spectrum.observed_at),
              instrument_name: text(raw.spectrum.instrument_name),
            }
          : undefined,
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
        ? {
            text: text(raw.alert.text)!,
            level: level(raw.alert.level),
            color: hex(raw.alert.color),
          }
        : undefined,
    prediction,
    blocks,
    isDefault: raw.default === true,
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

const MAX_RUNS = 12;
const MAX_HISTORY_CLASSES = 8;

// Class probabilities of a card: the bars or tiles that hold its predicted class,
// else its first bars or tiles (a class named "SN" over tiles "SN_Ia", "SN_CC"),
// else that class alone.
const classScores = (card: SummaryCard): Map<string, number> => {
  if (!card.prediction) return new Map();
  const label = card.prediction.label;
  const found: [string, number][][] = [];
  for (const type of ["bars", "scores"] as const) {
    for (const b of card.blocks) {
      const pairs: [string, number][] =
        b.type === "bars" && type === "bars"
          ? b.items.map((i) => [i.name, i.value / b.max])
          : b.type === "scores" && type === "scores"
            ? b.scores.map((i) => [i.name, i.score])
            : [];
      if (pairs.length) found.push(pairs);
    }
  }
  const pairs =
    found.find((f) => f.some(([name]) => name === label)) ?? found[0];
  if (pairs) return new Map(pairs);
  const p = card.prediction.probability;
  return !label || p === undefined ? new Map() : new Map([[label, p]]);
};

// Completed runs of the service of a card on its source, oldest first, up to the
// run that is shown.
const serviceRuns = <T extends AnalysisRow>(
  analyses: T[] | undefined,
  shown: AnalysisCard<T>,
): { at: string; card: SummaryCard }[] => {
  const service = (a: AnalysisRow) =>
    a.analysis_service_id ?? a.analysis_service_name;
  const at = (a: AnalysisRow) => a.created_at ?? "";
  return (analyses ?? [])
    .filter(
      (a) =>
        a.status === "completed" &&
        service(a) === service(shown.analysis) &&
        at(a) <= at(shown.analysis),
    )
    .sort((a, b) => at(a).localeCompare(at(b)))
    .slice(-MAX_RUNS)
    .flatMap((a) => {
      const card =
        a.id === shown.analysis.id
          ? shown.card
          : parseSummaryCard(a.summary_card);
      return card ? [{ at: at(a), card }] : [];
    });
};

const runDate = (at: string) => `${at.slice(5, 7)}/${at.slice(8, 10)}`;

// Heatmap of the class probabilities of a service over its runs on one source, up
// to the run that is shown. Null with fewer than two runs that carry probabilities.
export const runHistory = <T extends AnalysisRow>(
  analyses: T[] | undefined,
  shown: AnalysisCard<T>,
): Extract<CardBlock, { type: "heatmap" }> | null => {
  const runs = serviceRuns(analyses, shown)
    .map((run) => ({ at: run.at, scores: classScores(run.card) }))
    .filter((run) => run.scores.size);
  if (runs.length < 2) return null;
  // Classes of the shown run first, by probability; then those of earlier runs.
  const best = new Map<string, number>();
  [...runs].reverse().forEach((run, age) =>
    run.scores.forEach((p, name) => {
      if (!best.has(name)) best.set(name, p - age);
    }),
  );
  const rows = [...best]
    .sort((a, b) => b[1] - a[1])
    .slice(0, MAX_HISTORY_CLASSES)
    .map(([name]) => name);
  return {
    type: "heatmap",
    title: "Class probability across runs",
    rows,
    columns: runs.map((run) => runDate(run.at)),
    values: rows.map((name) =>
      runs.map((run) => {
        const p = run.scores.get(name);
        return p === undefined ? null : Math.round(100 * p) / 100;
      }),
    ),
    level: "default",
    max: 1,
    xLabel: "date of the run",
    showValues: runs.length <= 6,
  };
};

const CURVE_COLORS = ["#457b9d", "#e63946", "#f4a261", "#2a9d8f", "#6d597a"];

const DATA_COLOR = "#6b7280";
const MAX_MAG_ERROR = 1;

const stride = <T>(rows: T[]): T[] => {
  const step = Math.ceil(rows.length / MAX_POINTS);
  return rows.filter((_, i) => i % step === 0);
};

// A `curves` block with the source's own photometry or spectrum under its series.
export const withSourceData = (
  block: Extract<CardBlock, { type: "curves" }>,
  source: { photometry?: any[] | undefined; spectra?: any[] | undefined },
  // filter -> [r, g, b] (config.bandpassesColors), the colours of the photometry plot
  filterColors?: Record<string, number[]>,
): Extract<CardBlock, { type: "curves" }> => {
  const filterColor = (filter?: string) => {
    const rgb = filter ? filterColors?.[filter] : undefined;
    return rgb?.length === 3
      ? `#${rgb.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`
      : undefined;
  };
  const series = block.series.map((s, i) => ({
    ...s,
    color:
      s.color ?? filterColor(s.filter) ?? CURVE_COLORS[i % CURVE_COLORS.length],
  }));
  if (block.overlay === "photometry") {
    const xs = series.flatMap((s) => s.x);
    const lo = xs.reduce((a, b) => Math.min(a, b), Infinity);
    const hi = xs.reduce((a, b) => Math.max(a, b), -Infinity);
    // Detections around the model's time span; years of history would flatten it.
    const pad = hi - lo || 1;
    const byFilter = new Map<string, any[]>();
    (source.photometry ?? []).forEach((p) => {
      if (num(p?.mjd) === undefined || num(p.mag) === undefined) return;
      // An error above a magnitude carries no shape and stretches the axis.
      if ((num(p.magerr) ?? 0) > MAX_MAG_ERROR) return;
      if (p.mjd < lo - pad || p.mjd > hi + pad) return;
      const filter = String(p.filter ?? "");
      byFilter.set(filter, [...(byFilter.get(filter) ?? []), p]);
    });
    const data: CurveSeries[] = [...byFilter]
      .slice(0, MAX_SERIES)
      .map(([filter, all]) => {
        const rows = stride(all);
        return {
          name: `${filter} (data)`,
          color:
            series.find((s) => s.filter === filter)?.color ??
            filterColor(filter) ??
            DATA_COLOR,
          mode: "points",
          dash: false,
          x: rows.map((p) => p.mjd),
          y: rows.map((p) => p.mag),
          yErr: rows.map((p) => num(p.magerr) ?? 0),
        };
      });
    return { ...block, series: [...data, ...series] };
  }
  if (block.overlay === "spectrum") {
    const spectra = source.spectra ?? [];
    const found =
      (block.spectrum && findSourceSpectrum(block.spectrum, spectra)) ??
      (spectra.length === 1 ? spectra[0] : undefined);
    // Model and data each on their median flux, as on the spectrum plot.
    const scaled = series.map((s) => {
      const norm = medianAbs(s.y);
      const scale = (ys?: number[]) => ys?.map((y) => y / norm);
      return {
        ...s,
        y: s.y.map((y) => y / norm),
        lower: scale(s.lower),
        upper: scale(s.upper),
      };
    });
    const wavelengths: unknown[] = found?.wavelengths ?? [];
    const fluxes: unknown[] = found?.fluxes ?? [];
    const rows = stride(
      wavelengths.flatMap((w, i) =>
        num(w) !== undefined && num(fluxes[i]) !== undefined
          ? [[w as number, fluxes[i] as number]]
          : [],
      ),
    );
    if (!rows.length) return { ...block, series: scaled };
    const norm = medianAbs(rows.map((r) => r[1]!));
    const data: CurveSeries = {
      name: [found.instrument_name, formatObservedAt(found.observed_at)]
        .filter(Boolean)
        .join(" "),
      color: DATA_COLOR,
      mode: "line",
      dash: false,
      x: rows.map((r) => r[0]!),
      y: rows.map((r) => r[1]! / norm),
    };
    return { ...block, series: [data, ...scaled] };
  }
  return block;
};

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
      // an MJD reads 59150, not 59,150
      separators: ".",
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      legend: { orientation: "h", x: 1, xanchor: "right", y: 1 },
      xaxis: {
        title: { text: block.xLabel ?? "" },
        zeroline: false,
        exponentformat: "none",
      },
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

// Heatmap of the meters of a service over its runs: each cell names the furthest
// mark the run reached ("10%", "1/week"). Null with fewer than two runs with a meter.
export const meterHistory = <T extends AnalysisRow>(
  analyses: T[] | undefined,
  shown: AnalysisCard<T>,
): Extract<CardBlock, { type: "heatmap" }> | null => {
  type Meter = Extract<CardBlock, { type: "meter" }>;
  const meters = (card: SummaryCard) =>
    card.blocks.filter(
      (b): b is Meter => b.type === "meter" && !!b.title && b.marks.length > 0,
    );
  const runs = serviceRuns(analyses, shown).filter(
    (run) => meters(run.card).length,
  );
  const rows = meters(shown.card).map((m) => m.title!);
  if (runs.length < 2 || !rows.length) return null;
  const cells = rows.map((title) =>
    runs.map((run) => {
      const m = meters(run.card).find((b) => b.title === title);
      if (!m) return null;
      const at = (v: number) => meterPosition(v, m.min, m.max, m.log);
      const reached = m.marks
        .filter((mark) => at(mark.value) <= at(m.value))
        .sort((a, b) => at(a.value) - at(b.value));
      return {
        share: reached.length / m.marks.length,
        label: reached[reached.length - 1]?.label ?? null,
      };
    }),
  );
  return {
    type: "heatmap",
    title: "Level reached in each run",
    rows,
    columns: runs.map((run) => runDate(run.at)),
    values: cells.map((row) => row.map((c) => c?.share ?? null)),
    labels: cells.map((row) => row.map((c) => c?.label ?? null)),
    level: "warning",
    color: meters(shown.card).find((m) => m.color)?.color,
    max: 1,
    xLabel: "date of the run",
    showValues: true,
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

export type Ancestors = Record<string, string[]>;

export interface TaxonomyLookup {
  ancestors: Ancestors;
  aliases: Record<string, string>;
  exactAliases: Record<string, string>;
}

const SN_TYPE =
  /^(?:i(?:a(?:x)?|b(?:\/c|c|n)?|c(?:bl|n)?|d(?:n)?|e(?:n)?|i(?:b(?:p)?|n|p|l|pec|norm|slsn|flash)?)?)(?:\s|$)/;

const cleanName = (name: string) =>
  name.trim().replace(/[_-]+/g, " ").replace(/\s+/g, " ");

// Strip leading supernova and "Type" prefixes while keeping the original case
// of the class token when needed for case-sensitive alias disambiguation.
const stripPrefix = (name: string) => {
  let stripped = cleanName(name);
  let low = stripped.toLowerCase();
  if (
    low === "sn" ||
    low === "sne" ||
    low === "supernova" ||
    low === "supernovae"
  ) {
    return "supernova";
  }
  const leading = /^(?:supernovae?|sne?)\s+/.exec(low);
  if (leading) {
    stripped = stripped.slice(leading[0].length);
    low = stripped.toLowerCase();
  }
  // "SNIa", "SNII", "SNIIn", "SNIb/c", "SNIcBL" without a space after "SN".
  if (low.startsWith("sn") && SN_TYPE.test(low.slice(2))) {
    stripped = stripped.slice(2);
    low = stripped.toLowerCase();
  }
  // "Type II", "Type I", "Type Ia", "Type IIP", but not "Type II Cepheid".
  if (
    low.startsWith("type ") &&
    !/\bceph/.test(low) &&
    SN_TYPE.test(low.slice(5))
  ) {
    stripped = stripped.slice(5);
  }
  return stripped;
};

// "Type II", "SN-II", "SNII" and "II" name one class; "SN" and "Supernova" name one class.
const key = (name: string) => stripPrefix(name).toLowerCase();

const followAlias = (start: string, aliases: Record<string, string>) => {
  let cur = start;
  const visited = new Set<string>();
  while (aliases[cur] && !visited.has(cur)) {
    visited.add(cur);
    cur = aliases[cur]!;
  }
  return cur;
};

// {ancestors, aliases} over every taxonomy: primary class names, their `other names`
// synonyms, and composite groupings (such as `Ib/c` above sibling `Ib`/`Ic` and
// `SLSN` above `*-SLSN` classes when no `SLSN` node exists).
export const taxonomyLookup = (
  taxonomies: any[] | undefined,
): TaxonomyLookup => {
  const rawAncestors: Record<string, string[]> = {};
  const aliasTargets: Record<string, Set<string>> = {};
  const exactTargets: Record<string, Set<string>> = {};
  const composites: [string, string[]][] = [];

  const collectPrimary = (node: any, out: Set<string>) => {
    if (!isObject(node) || typeof node.class !== "string") return;
    out.add(key(node.class));
    if (Array.isArray(node.subclasses)) {
      node.subclasses.forEach((sub: any) => collectPrimary(sub, out));
    }
  };

  (taxonomies ?? []).forEach((taxonomy) => {
    const root = taxonomy?.hierarchy;
    const ownPrimary = new Set<string>();
    collectPrimary(root, ownPrimary);

    const walk = (node: any, above: string[]) => {
      if (!isObject(node) || typeof node.class !== "string") return;
      const name = key(node.class);
      rawAncestors[name] = [
        ...new Set([...(rawAncestors[name] ?? []), ...above]),
      ];
      const others = node["other names"];
      if (Array.isArray(others)) {
        others.forEach((other: unknown) => {
          if (typeof other !== "string" || !other.trim()) return;
          const aliasKey = key(other);
          // An `other name` must not shadow a primary class in the same taxonomy
          // (e.g. "SN II" on II-norm must not shadow the parent class "Type II").
          if (!aliasKey || aliasKey === name || ownPrimary.has(aliasKey)) {
            return;
          }
          if (!aliasTargets[aliasKey]) aliasTargets[aliasKey] = new Set();
          aliasTargets[aliasKey]!.add(name);
          const exact = stripPrefix(other);
          if (!exactTargets[exact]) exactTargets[exact] = new Set();
          exactTargets[exact]!.add(name);
        });
      }
      const subs = Array.isArray(node.subclasses) ? node.subclasses : [];
      const siblingKeys = new Set<string>(
        subs
          .filter((sub: any) => isObject(sub) && typeof sub.class === "string")
          .map((sub: any) => key(sub.class)),
      );
      siblingKeys.forEach((sib) => {
        const match = /^([a-z]+)([a-z])\/([a-z])$/.exec(sib);
        if (!match) return;
        const left = `${match[1]}${match[2]}`;
        const right = `${match[1]}${match[3]}`;
        if (siblingKeys.has(left) && siblingKeys.has(right)) {
          composites.push([sib, [left, right]]);
        }
      });
      subs.forEach((sub: any) => walk(sub, [...above, name]));
    };

    walk(root, []);
  });

  const aliases: Record<string, string> = {};
  Object.entries(aliasTargets).forEach(([aliasKey, targets]) => {
    if (targets.size === 1) {
      aliases[aliasKey] = [...targets][0]!;
    }
  });

  // Resolve multi-target aliases when targets collapse to one canonical class
  // (e.g. "SLSN Type I" -> {"Ic-SLSN", "SLSN I"} -> "Ic-SLSN") or share one coarsest node.
  Object.entries(aliasTargets).forEach(([aliasKey, targets]) => {
    if (aliases[aliasKey]) return;
    const mapped = [
      ...new Set([...targets].map((t) => followAlias(t, aliases))),
    ];
    if (mapped.length === 1) {
      aliases[aliasKey] = mapped[0]!;
      return;
    }
    const roots = mapped.filter((cand) =>
      mapped.every(
        (other) =>
          other === cand ||
          (rawAncestors[other] ?? []).some(
            (parent) => followAlias(parent, aliases) === cand,
          ),
      ),
    );
    if (roots.length === 1) {
      aliases[aliasKey] = roots[0]!;
    }
  });

  // Case-sensitive fallback for collisions caused by case folding ("II-P" vs "II-p").
  const exactAliases: Record<string, string> = {};
  Object.entries(exactTargets).forEach(([exact, targets]) => {
    if (aliases[exact.toLowerCase()]) return;
    const mapped = [
      ...new Set([...targets].map((t) => followAlias(t, aliases))),
    ];
    if (mapped.length === 1) {
      exactAliases[exact] = mapped[0]!;
    }
  });

  const ancestors: Ancestors = {};
  Object.entries(rawAncestors).forEach(([nodeName, above]) => {
    const canonical = followAlias(nodeName, aliases);
    const merged = new Set(ancestors[canonical] ?? []);
    above.forEach((parent) => {
      const canonicalParent = followAlias(parent, aliases);
      if (canonicalParent !== canonical) merged.add(canonicalParent);
    });
    ancestors[canonical] = [...merged];
  });

  composites.forEach(([parent, children]) => {
    const canonicalParent = followAlias(parent, aliases);
    const childSet = new Set(children.map((c) => followAlias(c, aliases)));
    Object.entries(ancestors).forEach(([nodeName, above]) => {
      if (nodeName.endsWith(" slsn") || nodeName === canonicalParent) return;
      if (childSet.has(nodeName) || above.some((a) => childSet.has(a))) {
        if (!above.includes(canonicalParent)) {
          ancestors[nodeName] = [...above, canonicalParent];
        }
      }
    });
  });

  const slsnNodes = Object.keys(ancestors).filter((n) => n.endsWith(" slsn"));
  if (!ancestors["slsn"] && slsnNodes.length > 0) {
    const shared = (ancestors[slsnNodes[0]!] ?? []).filter((a) =>
      slsnNodes.every((n) => (ancestors[n] ?? []).includes(a)),
    );
    ancestors["slsn"] = shared;
    slsnNodes.forEach((n) => {
      const above = ancestors[n] ?? [];
      if (!above.includes("slsn")) ancestors[n] = [...above, "slsn"];
    });
  }

  return { ancestors, aliases, exactAliases };
};

// {class: its ancestors} over every taxonomy, so "Ia" and "Supernova" can be read as compatible.
export const taxonomyAncestors = (taxonomies: any[] | undefined): Ancestors =>
  taxonomyLookup(taxonomies).ancestors;

const isTaxonomyLookup = (
  value: Ancestors | TaxonomyLookup,
): value is TaxonomyLookup =>
  isObject(value) && isObject(value.ancestors) && isObject(value.aliases);

const canonicalKey = (name: string, lookup: TaxonomyLookup): string => {
  const { ancestors, aliases, exactAliases } = lookup;
  const k = key(name);
  if (aliases[k]) return followAlias(k, aliases);
  if (ancestors[k]) return k;
  const exact = stripPrefix(name);
  if (exactAliases[exact]) return exactAliases[exact]!;
  // Strip trailing "-like" / " like" only when the full name is not itself a taxonomy node
  // (e.g. "Ia-02cx like" -> "ia 02cx", while keeping "Nova-like").
  if (k.endsWith(" like")) {
    const trimmed = k.slice(0, -5).trim();
    if (aliases[trimmed]) return followAlias(trimmed, aliases);
    if (ancestors[trimmed]) return trimmed;
  }
  return k;
};

export type Agreement = "agree" | "consistent" | "disagree";

export interface ModelCall {
  analysisId: number;
  service: string;
  // The class that is compared: the taxonomy name when the service gives one.
  name: string | null;
  prediction: CardPrediction;
  // False when this service's class is incompatible with most of the other classes.
  compatible: boolean;
}

export interface ModelComparison {
  agreement: Agreement | null;
  calls: ModelCall[];
}

// Compare the classes of the services that carry a prediction. Two classes are compatible
// when they are equal or one is an ancestor of the other on a taxonomy. Null below two services.
export const compareModels = (
  cards: AnalysisCard[],
  taxonomy: Ancestors | TaxonomyLookup = {},
): ModelComparison | null => {
  const lookup: TaxonomyLookup = isTaxonomyLookup(taxonomy)
    ? taxonomy
    : { ancestors: taxonomy, aliases: {}, exactAliases: {} };
  const { ancestors } = lookup;
  const calls: ModelCall[] = cards.flatMap(({ analysis, card }) => {
    const p = card.prediction;
    if (!p) return [];
    return [
      {
        analysisId: analysis.id,
        service: analysis.analysis_service_name ?? card.title,
        name: p.label === null ? null : (p.classification ?? p.label),
        prediction: p,
        compatible: true,
      },
    ];
  });
  if (calls.length < 2) return null;

  const fits = (a: string, b: string) =>
    a === b ||
    (ancestors[a] ?? []).includes(b) ||
    (ancestors[b] ?? []).includes(a);
  const named = calls.filter((c) => c.name !== null);
  const resolved = named.map((c) => canonicalKey(c.name!, lookup));
  // A service stands out when its class is incompatible with most of the others.
  const clashes = resolved.map(
    (a) => resolved.filter((b) => !fits(a, b)).length,
  );
  named.forEach((c, i) => {
    c.compatible = clashes[i]! <= (named.length - 1) / 2;
  });

  let agreement: Agreement | null = null;
  if (named.length >= 2) {
    if (clashes.some((n) => n > 0)) agreement = "disagree";
    else if (new Set(resolved).size === 1) agreement = "agree";
    else agreement = "consistent";
  }
  return { agreement, calls };
};
