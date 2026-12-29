import { describe, expect, it } from "bun:test";

import {
  appendOutput,
  assistantContext,
  isEdited,
  loadResultsCode,
  missingSetup,
  newCell,
  toNotebook,
  toPageCells,
  type PageCell,
} from "./notebookCells";
import type { CellOutput } from "./pyodideRunner";
import { buildSourceNotebook } from "./sourceNotebook";

const notebook = buildSourceNotebook({
  host: "https://fritz.science",
  objId: "ZTF21abc",
  snapshot: "AAAA",
  savedAt: "2026-12-29 14:02 UTC",
});

const change = (cells: PageCell[], id: string, to: Partial<PageCell>) =>
  cells.map((cell) => (cell.id === id ? { ...cell, ...to } : cell));

const failure: CellOutput = {
  kind: "error",
  ename: "NameError",
  evalue: "x",
  traceback: `${"frame\n".repeat(500)}NameError: x`,
};

describe("toPageCells and toNotebook", () => {
  it("round-trips an untouched notebook", () => {
    expect(toNotebook(notebook, toPageCells(notebook))).toEqual(notebook);
  });

  it("saves edits, new cells and outputs as nbformat", () => {
    const cells = [
      ...change(toPageCells(notebook), "analysis", {
        source: "a\nb",
        count: 3,
        outputs: [
          { kind: "stream", stream: "stdout", text: "hi\n" },
          { kind: "image", mime: "image/png", data: "iVBO" },
        ],
      }),
      newCell("markdown", "note"),
    ];
    const saved = toNotebook(notebook, cells).cells;
    const analysis = saved.find((cell) => cell.id === "analysis")!;
    expect(analysis.source).toEqual(["a\n", "b"]);
    expect(analysis.execution_count).toBe(3);
    expect(analysis.outputs?.map((o) => o["output_type"])).toEqual([
      "stream",
      "display_data",
    ]);
    expect(saved.at(-1)).toMatchObject({
      cell_type: "markdown",
      source: ["note"],
    });
    expect(saved.at(-1)).not.toHaveProperty("outputs");
  });
});

describe("isEdited", () => {
  it("ignores reloaded data and empty new cells", () => {
    const cells = toPageCells(notebook);
    expect(isEdited(change(cells, "source", { source: "new data" }))).toBe(
      false,
    );
    expect(isEdited([...cells, newCell("code")])).toBe(false);
    expect(isEdited([...cells, newCell("code", "1")])).toBe(true);
    expect(isEdited(change(cells, "analysis", { source: "1" }))).toBe(true);
  });
});

describe("missingSetup", () => {
  const cells = toPageCells(notebook);
  it("runs the data and helpers first, once", () => {
    expect(missingSetup(["analysis"], cells, new Set())).toEqual([
      "source",
      "load",
    ]);
    expect(
      missingSetup(["analysis"], cells, new Set(["source", "load"])),
    ).toEqual([]);
    expect(missingSetup(["load"], cells, new Set())).toEqual(["source"]);
    expect(missingSetup(["source"], cells, new Set())).toEqual([]);
  });
});

describe("appendOutput", () => {
  it("joins text on one stream only", () => {
    const out = (stream: "stdout" | "stderr", text: string): CellOutput => ({
      kind: "stream",
      stream,
      text,
    });
    const all = [out("stdout", "a"), out("stdout", "b"), out("stderr", "c")];
    expect(all.reduce(appendOutput, [] as CellOutput[])).toEqual([
      out("stdout", "ab"),
      out("stderr", "c"),
    ]);
  });
});

describe("assistantContext", () => {
  it("leaves out the saved data and cells nobody touched", () => {
    const cells = change(toPageCells(notebook), "analysis", {
      source: "print(1)",
    });
    expect(assistantContext("ZTF21abc", "idle", cells).cells).toEqual([
      { cell_type: "code", source: "print(1)" },
    ]);
  });

  it("keeps the end of a long traceback, and never the data of a failed setup cell", () => {
    const cells = change(toPageCells(notebook), "source", {
      outputs: [failure],
    });
    const [cell] = assistantContext("ZTF21abc", "idle", cells).cells;
    expect(cell?.source).not.toContain("SNAPSHOT");
    expect(cell?.error?.length).toBeLessThan(1000);
    expect(cell?.error).toEndWith("NameError: x");
  });
});

describe("loadResultsCode", () => {
  it("keeps a service name on the comment line", () => {
    const [comment, ...rest] = loadResultsCode(7, "fit\nimport os").split("\n");
    expect(comment).toBe("# Results of fit import os, analysis 7");
    expect(rest).toEqual(["results_7 = get_analysis_results(7)", "results_7"]);
  });
});
