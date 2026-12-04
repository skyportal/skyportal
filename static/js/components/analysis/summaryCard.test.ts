import { describe, it, expect } from "bun:test";

import {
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
