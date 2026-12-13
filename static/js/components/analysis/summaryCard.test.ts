import { describe, it, expect } from "bun:test";

import {
  compareModels,
  curveFigure,
  withSourceData,
  latestSummaryCards,
  meterHistory,
  meterPosition,
  parseSummaryCard,
  runHistory,
  taxonomyAncestors,
  taxonomyLookup,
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
    const one = { title: "M", blocks: [{ type: "text", text: "x" }] };
    expect(parseSummaryCard(one)?.isDefault).toBe(false);
    expect(parseSummaryCard({ ...one, default: true })?.isDefault).toBe(true);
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

describe("service colours", () => {
  it("keeps a colour on flags and on the alert, and drops a malformed one", () => {
    const parsed = parseSummaryCard({
      title: "M",
      alert: { text: "anomaly", level: "warning", color: "#e11d6a" },
      blocks: [
        {
          type: "flags",
          items: [
            { label: "a", level: "warning", color: "#e11d6a" },
            { label: "b", level: "warning", color: "pink" },
          ],
        },
      ],
    })!;
    expect(parsed.alert?.color).toBe("#e11d6a");
    const [flags] = parsed.blocks as any[];
    expect(flags.items.map((i: any) => i.color)).toEqual([
      "#e11d6a",
      undefined,
    ]);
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
    expect(layout.xaxis.exponentformat).toBe("none");
    expect(layout.separators).toBe(".");
    expect(layout.shapes).toHaveLength(1);
  });
});

describe("withSourceData", () => {
  const block = (extra: object) =>
    parseSummaryCard({
      title: "fit",
      blocks: [{ type: "curves", ...extra }],
    })!.blocks[0] as any;

  it("draws the photometry near the model under it, coloured by filter", () => {
    const curves = block({
      overlay: "photometry",
      series: [{ filter: "ztfr", mode: "line", x: [100, 110], y: [19, 20] }],
    });
    const photometry = [
      { mjd: 101, mag: 19.1, magerr: 0.1, filter: "ztfr" },
      { mjd: 105, mag: 19.4, magerr: null, filter: "ztfg" },
      { mjd: 106, mag: null, filter: "ztfr" },
      { mjd: 300, mag: 21, filter: "ztfr" },
    ];
    const { series } = withSourceData(curves, { photometry });
    expect(series.map((s) => s.name)).toEqual([
      "ztfr (data)",
      "ztfg (data)",
      undefined,
    ]);
    expect(series[0]!.x).toEqual([101]);
    expect(series[0]!.color).toBe(series[2]!.color);
    expect(series[1]!.yErr).toEqual([0]);
    expect(withSourceData(curves, {}).series).toHaveLength(1);
  });

  it("takes the filter colours of the photometry plot and drops noisy points", () => {
    const curves = block({
      overlay: "photometry",
      series: [{ filter: "ztfr", mode: "line", x: [100, 110], y: [19, 20] }],
    });
    const photometry = [
      { mjd: 101, mag: 19.1, magerr: 0.1, filter: "ztfr" },
      { mjd: 102, mag: 25, magerr: 9, filter: "ztfr" },
      { mjd: 105, mag: 19.4, magerr: 0.2, filter: "ztfg" },
      { mjd: 106, mag: 19.6, magerr: 0.2, filter: "ztfi" },
    ];
    const { series } = withSourceData(
      curves,
      { photometry },
      { ztfr: [255, 0, 0], ztfg: [0, 128, 0] },
    );
    expect(series.map((s) => [s.name, s.color])).toEqual([
      ["ztfr (data)", "#ff0000"],
      ["ztfg (data)", "#008000"],
      ["ztfi (data)", "#6b7280"],
      [undefined, "#ff0000"],
    ]);
    expect(series[0]!.x).toEqual([101]);
  });

  it("finds the fitted spectrum and scales it and the model alike", () => {
    const curves = block({
      overlay: "spectrum",
      spectrum: { observed_at: "2026-11-28 11:48:37", instrument_name: "" },
      series: [{ mode: "line", x: [4000, 5000, 6000], y: [2, 4, 6] }],
    });
    const spectra = [
      {
        observed_at: "2026-11-01T00:00:00",
        wavelengths: [1],
        fluxes: [1],
      },
      {
        observed_at: "2026-11-28T11:48:37.000",
        instrument_name: "SEDM",
        wavelengths: [4000, 5000, 6000],
        fluxes: [10, 20, null],
      },
    ];
    const { series } = withSourceData(curves, { spectra });
    expect(series[0]!.name).toBe("SEDM 11/28/26 11:48");
    expect(series[0]!.y).toEqual([10 / 15, 20 / 15]);
    expect(series[1]!.y).toEqual([0.5, 1, 1.5]);
    // No matching spectrum: the model alone.
    expect(withSourceData(curves, { spectra: [] }).series).toHaveLength(1);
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

describe("runHistory", () => {
  const run = (
    id: number,
    at: string,
    probabilities: Record<string, number>,
  ) => {
    const [label, probability] = Object.entries(probabilities).sort(
      (a, b) => b[1] - a[1],
    )[0]!;
    return row(
      id,
      "clf",
      {
        title: "clf",
        prediction: { label, probability },
        blocks: [{ type: "scores", scores: probabilities }],
      },
      at,
    );
  };

  it("lines up the class probabilities of the runs of one service", () => {
    const runs = [
      run(1, "1", { Ia: 0.5, II: 0.4, AGN: 0.1 }),
      run(2, "3", { Ia: 0.914, II: 0.086 }),
      run(3, "5", { II: 0.9 }),
      row(
        4,
        "clf",
        { title: "clf", blocks: [{ type: "text", text: "x" }] },
        "2",
      ),
      row(5, "other", card("Ia"), "2"),
    ];
    const shown = latestSummaryCards(runs.slice(0, 2))[0]!;
    const history = runHistory(runs, shown)!;
    expect(history.rows).toEqual(["Ia", "II", "AGN"]);
    expect(history.columns).toEqual(["01/01", "01/03"]);
    expect(history.values).toEqual([
      [0.5, 0.91],
      [0.4, 0.09],
      [0.1, null],
    ]);
  });

  it("needs two runs with probabilities", () => {
    const runs = [run(1, "1", { Ia: 0.5 }), row(2, "clf", card(null), "2")];
    expect(runHistory(runs, latestSummaryCards(runs)[0]!)).toBeNull();
  });

  it("keeps the probabilities of a run that gave no class", () => {
    const noClass = (id: number, at: string, scores: Record<string, number>) =>
      row(
        id,
        "clf",
        {
          title: "clf",
          prediction: { label: null },
          blocks: [{ type: "scores", scores }],
        },
        at,
      );
    const runs = [
      noClass(1, "1", { AGN: 0.6, Ia: 0.4 }),
      noClass(2, "2", { AGN: 0.7, Ia: 0.3 }),
    ];
    const history = runHistory(runs, latestSummaryCards(runs)[0]!)!;
    expect(history.rows).toEqual(["AGN", "Ia"]);
    expect(history.values).toEqual([
      [0.6, 0.7],
      [0.4, 0.3],
    ]);
  });

  it("reads the tiles when the class is named differently", () => {
    const coarse = (id: number, at: string, scores: Record<string, number>) =>
      row(
        id,
        "clf",
        {
          title: "clf",
          prediction: { label: "SN" },
          blocks: [{ type: "scores", scores }],
        },
        at,
      );
    const runs = [
      coarse(1, "1", { SN_Ia: 0.6, SN_CC: 0.4 }),
      coarse(2, "2", { SN_Ia: 0.8, SN_CC: 0.2 }),
    ];
    const history = runHistory(runs, latestSummaryCards(runs)[0]!)!;
    expect(history.rows).toEqual(["SN_Ia", "SN_CC"]);
    expect(history.values).toEqual([
      [0.6, 0.8],
      [0.4, 0.2],
    ]);
  });
});

describe("meterHistory", () => {
  const withMeter = (id: number, at: string, value: number) =>
    row(
      id,
      "clf",
      {
        title: "clf",
        blocks: [
          {
            type: "meter",
            title: "Anomaly",
            value,
            min: 1,
            max: 0.001,
            log: true,
            marks: [
              { value: 0.1, label: "10%" },
              { value: 0.05, label: "5%" },
              { value: 0.01, label: "1%" },
            ],
          },
        ],
      },
      at,
    );

  it("names the furthest mark each run reached", () => {
    const runs = [
      withMeter(1, "1", 0.4),
      withMeter(2, "2", 0.08),
      withMeter(3, "3", 0.02),
    ];
    const history = meterHistory(runs, latestSummaryCards(runs)[0]!)!;
    expect(history.rows).toEqual(["Anomaly"]);
    expect(history.columns).toEqual(["01/01", "01/02", "01/03"]);
    expect(history.labels).toEqual([[null, "10%", "5%"]]);
    expect(history.level).toBe("warning");
    expect(history.color).toBeUndefined();
    expect(history.values[0]![0]).toBe(0);
    expect(history.values[0]![2]).toBeCloseTo(2 / 3);
  });

  it("takes the colour of the meter", () => {
    const pink = (id: number, at: string) => {
      const r = withMeter(id, at, 0.08);
      (r.summary_card as any).blocks[0].color = "#e11d6a";
      return r;
    };
    const runs = [pink(1, "1"), pink(2, "2")];
    const history = meterHistory(runs, latestSummaryCards(runs)[0]!)!;
    expect(history.color).toBe("#e11d6a");
  });

  it("needs two runs with a meter", () => {
    const runs = [withMeter(1, "1", 0.4), row(2, "clf", card("Ia"), "2")];
    expect(meterHistory(runs, latestSummaryCards(runs)[0]!)).toBeNull();
  });
});

describe("meterPosition", () => {
  it("runs from min on the left to max on the right, clipped", () => {
    expect(meterPosition(5, 0, 10, false)).toBe(0.5);
    expect(meterPosition(10, 100, 1, true)).toBeCloseTo(0.5);
    expect(meterPosition(1000, 100, 1, true)).toBe(0);
  });
});

describe("compareModels", () => {
  const ancestors = taxonomyAncestors([
    {
      hierarchy: {
        class: "Time-domain Source",
        subclasses: [
          {
            class: "Supernova",
            subclasses: [{ class: "Ia" }, { class: "II" }],
          },
          { class: "AGN" },
        ],
      },
    },
  ]);
  const compare = (...cards: unknown[]) =>
    compareModels(
      latestSummaryCards(cards.map((c, i) => row(i, "s".repeat(i + 1), c))),
      ancestors,
    );

  it("needs two services with a prediction", () => {
    expect(compare(card("Ia"))).toBeNull();
    expect(
      compare(card("Ia"), {
        title: "M",
        blocks: [{ type: "text", text: "x" }],
      }),
    ).toBeNull();
  });

  it("reads equal classes as agreement, whatever their spelling", () => {
    expect(compare(card("SN_Ia", "Ia"), card("ia"))?.agreement).toBe("agree");
    expect(compare(card("SN-II"), card("II"))?.agreement).toBe("agree");
    expect(compare(card("SN"), card("Ia"))?.agreement).toBe("consistent");
  });

  it("reads a class and its ancestor as consistent", () => {
    const c = compare(card("SN", "Supernova"), card("Ia"));
    expect(c?.agreement).toBe("consistent");
    expect(c?.calls.every((x) => x.compatible)).toBe(true);
  });

  it("marks the services whose classes are incompatible", () => {
    const c = compare(card("Ia"), card("SN", "Supernova"), card("AGN"));
    expect(c?.agreement).toBe("disagree");
    expect(c?.calls.map((x) => x.compatible)).toEqual([true, true, false]);
    const two = compare(card("Ia"), card("II"));
    expect(two?.agreement).toBe("disagree");
    expect(two?.calls.map((x) => x.compatible)).toEqual([false, false]);
  });

  it("lists a service without a class and leaves it out of the verdict", () => {
    const c = compare(card("Ia"), card(null));
    expect(c?.agreement).toBeNull();
    expect(c?.calls.map((x) => x.name)).toEqual(["Ia", null]);
    expect(compare(card("Ia"), card("Ia"), card(null))?.agreement).toBe(
      "agree",
    );
  });

  it("matches Type/SN prefixes and taxonomy other names without shadowing", () => {
    const lookup = taxonomyLookup([
      {
        hierarchy: {
          class: "Time-domain Source",
          subclasses: [
            {
              class: "Tidal Disruption Event",
              "other names": ["TDE"],
            },
            {
              class: "Supernova",
              "other names": ["SN", "SNe"],
              subclasses: [
                {
                  class: "Type I",
                  "other names": ["SN Type I"],
                  subclasses: [
                    {
                      class: "Ia",
                      "other names": ["SN Ia", "SNIa", "Ia-p"],
                      subclasses: [
                        { class: "Ia-norm" },
                        { class: "Ia-pec", "other names": ["Ia-p"] },
                        { class: "Ia-02cx", "other names": ["Iax"] },
                        {
                          class: "Ia-03fg",
                          "other names": ["super Chandra", "Ia-SC"],
                        },
                      ],
                    },
                    { class: "Ib", "other names": ["SN Ib", "SNIb"] },
                    {
                      class: "Ic",
                      "other names": ["SN Ic", "SNIc"],
                      subclasses: [
                        {
                          class: "Ic-SLSN",
                          "other names": ["SLSN-I", "SLSN I", "SLSN Type I"],
                        },
                      ],
                    },
                    {
                      class: "Ib/c",
                      "other names": ["SN Ib/c", "SNIb/c", "Ibc"],
                    },
                  ],
                },
                {
                  class: "Type II",
                  "other names": ["SN Type II"],
                  subclasses: [
                    {
                      class: "II-norm",
                      "other names": ["SN II", "SNII", "SN II-norm"],
                      subclasses: [
                        {
                          class: "IIP",
                          "other names": ["SN II-P", "SNIIP"],
                        },
                      ],
                    },
                    { class: "IIn", "other names": ["SN IIn"] },
                    { class: "IIb", "other names": ["SN IIb", "SN II-b"] },
                    {
                      class: "II-pec",
                      "other names": ["SN II-p", "II-p", "SNIIp"],
                    },
                    {
                      class: "II-SLSN",
                      "other names": ["SLSN-II", "SLSN II"],
                    },
                  ],
                },
              ],
            },
            {
              class: "Novae",
              subclasses: [{ class: "Nova-like" }],
            },
            {
              class: "Population II Cepheid",
              "other names": ["Type II Cepheid"],
            },
          ],
        },
      },
      {
        // Older taxonomy version where "SLSN I" was the primary class name.
        hierarchy: {
          class: "Supernova",
          subclasses: [
            {
              class: "Type I",
              subclasses: [{ class: "SLSN I", "other names": ["SLSN Type I"] }],
            },
          ],
        },
      },
    ]);
    const check = (...items: unknown[]) =>
      compareModels(
        latestSummaryCards(items.map((c, i) => row(i, "m".repeat(i + 1), c))),
        lookup,
      );

    // Spelling variants of Type II and Ia
    expect(check(card("Type II", "Type II"), card("SN-II"))?.agreement).toBe(
      "agree",
    );
    expect(
      check(card("Type II", "Type II"), card("SN-II"), card("II"))?.agreement,
    ).toBe("agree");
    expect(check(card("SNII"), card("SN Type II"))?.agreement).toBe("agree");
    expect(check(card("SNIa"), card("Type Ia"))?.agreement).toBe("agree");

    // "SN II" on II-norm must not shadow parent Type II, so IIb / IIn stay consistent
    expect(check(card("SN-II"), card("IIb"))?.agreement).toBe("consistent");
    expect(check(card("II"), card("IIn"))?.agreement).toBe("consistent");
    expect(check(card("Type II"), card("II-norm"))?.agreement).toBe(
      "consistent",
    );
    const split = check(card("IIb"), card("SN-II"), card("Ia"));
    expect(split?.agreement).toBe("disagree");
    expect(split?.calls.map((x) => x.compatible)).toEqual([true, true, false]);

    // Taxonomy `other names` (including cross-taxonomy SLSN-I -> Ic-SLSN)
    expect(check(card("TDE"), card("Tidal Disruption Event"))?.agreement).toBe(
      "agree",
    );
    expect(check(card("SLSN-I"), card("Ic-SLSN"))?.agreement).toBe("agree");
    expect(check(card("SLSN Type I"), card("Ic-SLSN"))?.agreement).toBe(
      "agree",
    );
    expect(check(card("super_chandra"), card("Ia"))?.agreement).toBe(
      "consistent",
    );
    expect(check(card("Ibc"), card("SN-Ib/c"))?.agreement).toBe("agree");

    // "-like" fallback without collapsing real taxonomy nodes like "Nova-like"
    expect(check(card("Ia-02cx like"), card("Ia"))?.agreement).toBe(
      "consistent",
    );
    expect(check(card("Nova-like"), card("Novae"))?.agreement).toBe(
      "consistent",
    );
    expect(check(card("Nova-like"), card("Nova"))?.agreement).toBe("disagree");

    // Case-sensitive disambiguation for II-P (Plateau) vs II-p (peculiar)
    expect(check(card("II-P"), card("IIP"))?.agreement).toBe("agree");
    expect(check(card("II-p"), card("II-pec"))?.agreement).toBe("agree");
    expect(check(card("II-P"), card("II-pec"))?.agreement).toBe("disagree");

    // Non-supernova "Type II" classes must not collide with Type II supernovae
    expect(check(card("Type II Cepheid"), card("Type II"))?.agreement).toBe(
      "disagree",
    );

    // Composite Ib/c above sibling Ib and Ic (without swallowing Ic-SLSN)
    expect(check(card("Ib/c"), card("Ib"))?.agreement).toBe("consistent");
    expect(check(card("Ib/c"), card("Ic"))?.agreement).toBe("consistent");
    expect(check(card("Ib"), card("Ic"))?.agreement).toBe("disagree");
    expect(check(card("Ib/c"), card("Ic-SLSN"))?.agreement).toBe("disagree");

    // Inferred SLSN parent above *-SLSN classes
    expect(check(card("SLSN"), card("Ic-SLSN"))?.agreement).toBe("consistent");
    expect(check(card("SLSN"), card("II-SLSN"))?.agreement).toBe("consistent");
    expect(check(card("SLSN"), card("Supernova"))?.agreement).toBe(
      "consistent",
    );
    expect(check(card("Ic-SLSN"), card("II-SLSN"))?.agreement).toBe("disagree");
    expect(check(card("SLSN"), card("Ia"))?.agreement).toBe("disagree");
  });
});
