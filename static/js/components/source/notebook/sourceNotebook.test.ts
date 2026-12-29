import { describe, expect, it } from "bun:test";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import {
  buildSourceNotebook,
  decodeSnapshot,
  encodeSnapshot,
  notebookText,
  sourceCell,
} from "./sourceNotebook";

const TEMPLATE_PATH = join(
  import.meta.dir,
  "../../../../../tools/source_notebook.ipynb",
);

const data = {
  source: {
    id: "ZTF21abc",
    ra: 10.5,
    dec: -20.25,
    note: "a 'quoted' \"name\"",
  },
  photometry: [{ mjd: 60000.5, filter: "ztfg", mag: 19.1, magerr: 0.05 }],
  spectra: [{ wavelengths: [4000, 5000], fluxes: [1, 2] }],
  annotations: [{ origin: "fit", data: { tE: 30.2 } }],
};

const options = {
  host: "https://fritz.science",
  objId: "ZTF21abc",
  savedAt: "2026-12-18 14:02 UTC",
};

describe("source notebook snapshot", () => {
  it("round-trips the data through gzip and base64", async () => {
    const snapshot = await encodeSnapshot(data);
    expect(snapshot).toMatch(/^[A-Za-z0-9+/]+=*$/);
    expect(await decodeSnapshot(snapshot)).toEqual(data);
  });

  it("encodes data larger than one base64 chunk", async () => {
    const many = {
      ...data,
      photometry: Array.from({ length: 5000 }, (_, i) => ({
        mjd: 60000 + i * Math.PI,
        mag: 19 + Math.sin(i),
      })),
    };
    expect(await decodeSnapshot(await encodeSnapshot(many))).toEqual(many);
  });
});

describe("buildSourceNotebook", () => {
  it("is a valid nbformat 4.5 notebook with unique cell ids", async () => {
    const snapshot = await encodeSnapshot(data);
    const notebook = buildSourceNotebook({ ...options, snapshot });
    expect(notebook.nbformat).toBe(4);
    expect(notebook.nbformat_minor).toBe(5);
    const ids = notebook.cells.map((cell) => cell.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const cell of notebook.cells) {
      expect(cell.id).toMatch(/^[a-zA-Z0-9-_]{1,64}$/);
      if (cell.cell_type === "code") {
        expect(cell.outputs).toEqual([]);
        expect(cell.execution_count).toBeNull();
      }
    }
  });

  it("saves the data in a hidden first code cell", async () => {
    const snapshot = await encodeSnapshot(data);
    const [, first] = buildSourceNotebook({ ...options, snapshot }).cells;
    const source = first.source.join("");
    expect(first.metadata).toEqual({
      cellView: "form",
      jupyter: { source_hidden: true },
    });
    expect(source).toContain('HOST = "https://fritz.science"');
    expect(source).toContain('OBJ_ID = "ZTF21abc"');
    expect(source).toContain(`SNAPSHOT = "${snapshot}"`);
    expect(source).toContain("Data saved 2026-12-18 14:02 UTC");
  });

  it("leaves the template's first cell visible and empty", () => {
    const [intro, first] = buildSourceNotebook({
      host: "",
      objId: "",
      snapshot: null,
    }).cells;
    expect(intro.source.join("")).toContain("Open in Colab");
    expect(first.metadata).toEqual({});
    expect(first.source).toContain('OBJ_ID = ""\n');
    expect(first.source.at(-1)).toBe("SNAPSHOT = None");
  });
});

describe("sourceCell", () => {
  it("copies the source and its data without the notebook's form title", async () => {
    const snapshot = await encodeSnapshot(data);
    const cell = sourceCell({ ...options, snapshot });
    expect(cell).not.toContain("#@title");
    expect(cell.split("\n")).toContain("REFRESH = False");
    expect(cell).toContain(`SNAPSHOT = "${snapshot}"`);
  });
});

describe("Colab template", () => {
  it("matches tools/source_notebook.ipynb", () => {
    const template = notebookText(
      buildSourceNotebook({ host: "", objId: "", snapshot: null }),
    );
    if (process.env.UPDATE_NOTEBOOK_TEMPLATE) {
      writeFileSync(TEMPLATE_PATH, template);
    }
    // Rewrite it with UPDATE_NOTEBOOK_TEMPLATE=1 bun test sourceNotebook
    expect(readFileSync(TEMPLATE_PATH, "utf8")).toBe(template);
  });
});
