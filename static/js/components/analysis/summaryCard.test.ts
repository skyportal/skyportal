import { describe, it, expect } from "bun:test";

import {
  curveFigure,
  latestSummaryCards,
  meterPosition,
  parseSummaryCard,
} from "./summaryCard";

const card = (label: string | null, classification?: string) => ({
  title: "M",
  prediction: { label, classification, probability: 0.8 },
});

const row = (id: number, service: string, summary_card: unknown, at = "1") => ({
  id,
  status: "completed",
  created_at: `2026-01-0${at}T00:00:00`,
  analysis_service_id: service.length,
  analysis_service_name: service,
  summary_card,
});

describe("parseSummaryCard", () => {
  it("needs a title and some content", () => {
    expect(parseSummaryCard(null)).toBeNull();
    expect(
      parseSummaryCard({ blocks: [{ type: "text", text: "x" }] }),
    ).toBeNull();
    expect(parseSummaryCard({ title: "M" })).toBeNull();
    expect(parseSummaryCard({ title: "M", blocks: "no" })).toBeNull();
  });

  it("keeps the blocks that follow the contract and drops the rest", () => {
    const parsed = parseSummaryCard({
      title: "M",
      blocks: [
        { type: "scores", scores: { Ia: 0.9, II: "high" } },
        { type: "scores", scores: [{ name: "Ia", score: 0.9, hint: "h" }] },
        { type: "flags", items: [{ label: "Alarm", level: "loud" }, {}] },
        { type: "meter", value: 3, min: 400, max: 0.3, log: true },
        { type: "meter", value: 0, min: 400, max: 0.3, log: true },
        { type: "table", rows: [["x1", 0.3], "bad"] },
        { type: "text", text: "  note " },
        { type: "plot" },
        { type: "plot", index: -1 },
        { type: "iframe", src: "http://x" },
        null,
      ],
    });
    expect(parsed?.blocks).toEqual([
      {
        type: "scores",
        title: undefined,
        scores: [{ name: "Ia", score: 0.9, hint: undefined }],
      },
      {
        type: "scores",
        title: undefined,
        scores: [{ name: "Ia", score: 0.9, hint: "h" }],
      },
      {
        type: "flags",
        items: [{ label: "Alarm", level: "default", hint: undefined }],
      },
      {
        type: "meter",
        title: undefined,
        value: 3,
        min: 400,
        max: 0.3,
        log: true,
        marks: [],
        level: "default",
        caption: undefined,
      },
      { type: "table", title: undefined, columns: [], rows: [["x1", "0.3"]] },
      { type: "text", text: "note", level: "default" },
      { type: "plot", index: 0, caption: undefined },
    ]);
  });

  it("reads a prediction without a class", () => {
    const parsed = parseSummaryCard({
      title: "M",
      prediction: { label: null, set: ["Ia", "II", 3], coverage: 0.9 },
    });
    expect(parsed?.prediction).toMatchObject({
      label: null,
      set: ["Ia", "II", "3"],
      coverage: 0.9,
    });
  });
});

describe("report blocks", () => {
  const blocks = (list: unknown[]) =>
    parseSummaryCard({ title: "M", blocks: list })?.blocks as any[];

  it("reads bars and scales them to the largest", () => {
    const [bars] = blocks([
      {
        type: "bars",
        items: [
          { name: "Ia", value: 0.5, highlight: true },
          { name: "II", value: 0.25 },
          { name: "bad", value: -1 },
        ],
      },
    ]);
    expect(bars.max).toBe(0.5);
    expect(bars.items.map((b: any) => b.highlight)).toEqual([true, false]);
  });

  it("reads a heatmap as rows by columns and blanks what is missing", () => {
    const [map] = blocks([
      {
        type: "heatmap",
        rows: ["Ia", "II"],
        columns: [3, 4, 5],
        values: [
          [0.2, 0.9],
          [0.8, "x", 0.1, 7],
        ],
      },
      { type: "heatmap", rows: ["Ia", "II"], columns: [3], values: [[1]] },
    ]);
    expect(map.columns).toEqual(["3", "4", "5"]);
    expect(map.values).toEqual([
      [0.2, 0.9, null],
      [0.8, null, 0.1],
    ]);
    expect(map.max).toBe(0.9);
    expect(
      blocks([
        { type: "heatmap", rows: ["a", "b"], columns: [1], values: [[1]] },
      ]),
    ).toBeUndefined();
  });

  it("keeps the points of a series that have x and y, with their columns", () => {
    const [curves] = blocks([
      {
        type: "curves",
        y_reversed: true,
        series: [
          {
            name: "g",
            color: "#008000",
            x: [1, 2, null, 4],
            y: [19, 19.5, 20, "x"],
            y_err: [0.1, 0.2, 0.3, 0.4],
          },
          {
            mode: "line",
            dash: true,
            color: "red",
            x: [5, 6],
            y: [20, 21],
            lower: [19.5, 20.5],
            upper: [20.5],
          },
          { x: [], y: [] },
        ],
        vlines: [{ x: 4.5, label: "now" }, {}],
      },
    ]);
    expect(curves.series).toHaveLength(2);
    expect(curves.series[0]).toMatchObject({
      x: [1, 2],
      y: [19, 19.5],
      yErr: [0.1, 0.2],
      mode: "points",
    });
    expect(curves.series[1]).toMatchObject({
      color: undefined,
      lower: undefined,
      upper: undefined,
    });
    expect(curves.vlines).toEqual([{ x: 4.5, label: "now" }]);
  });

  it("thins a long series", () => {
    const x = Array.from({ length: 9000 }, (_, i) => i);
    const [curves] = blocks([{ type: "curves", series: [{ x, y: x }] }]);
    expect(curves.series[0].x.length).toBeLessThanOrEqual(2000);
    expect(curves.series[0].x[1]).toBe(5);
  });

  it("builds a band and a curve for a series with an interval", () => {
    const [curves] = blocks([
      {
        type: "curves",
        y_reversed: true,
        series: [
          {
            name: "r",
            color: "#ff0000",
            mode: "line",
            x: [1, 2],
            y: [20, 21],
            lower: [19, 20],
            upper: [21, 22],
          },
        ],
        vlines: [{ x: 1.5 }],
      },
    ]);
    const { data, layout } = curveFigure(curves);
    expect(data).toHaveLength(2);
    expect(data[0]).toMatchObject({
      fill: "toself",
      x: [1, 2, 2, 1],
      y: [21, 22, 20, 19],
    });
    expect(data[1]).toMatchObject({ mode: "lines", name: "r" });
    expect(layout.yaxis.autorange).toBe("reversed");
    expect(layout.shapes).toHaveLength(1);
  });
});

describe("latestSummaryCards", () => {
  it("keeps the latest completed run with a card for each service", () => {
    const cards = latestSummaryCards([
      row(1, "flare", card("Ia"), "1"),
      row(2, "flare", card("II"), "3"),
      row(3, "flare", null, "4"),
      { ...row(4, "flare", card("Ib"), "5"), status: "failure" },
      row(5, "astranet", card("Ia"), "2"),
      row(6, "snid", undefined, "2"),
    ]);
    expect(cards.map((c) => c.analysis.id)).toEqual([5, 2]);
  });
});

describe("meterPosition", () => {
  it("runs from min on the left to max on the right, clipped", () => {
    expect(meterPosition(5, 0, 10, false)).toBe(0.5);
    expect(meterPosition(10, 100, 1, true)).toBeCloseTo(0.5);
    expect(meterPosition(1000, 100, 1, true)).toBe(0);
  });
});
