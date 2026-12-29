// Jupyter notebooks for one source: its data saved inside, plus the code to
// reload it from the API and plot it. The same cells, with no source filled
// in, make the Colab template in tools/source_notebook.ipynb.

export interface SourceNotebookData {
  source: Record<string, any>;
  photometry: Record<string, any>[];
  spectra: Record<string, any>[];
  annotations: Record<string, any>[];
}

export interface SourceCellOptions {
  host: string;
  objId: string;
  // gzip-compressed JSON of a SourceNotebookData, base64-encoded
  snapshot: string | null;
  savedAt?: string;
}

interface NotebookCell {
  cell_type: "markdown" | "code";
  id: string;
  metadata: Record<string, unknown>;
  source: string[];
  execution_count?: null;
  outputs?: never[];
}

export interface Notebook {
  nbformat: 4;
  nbformat_minor: 5;
  metadata: Record<string, unknown>;
  cells: NotebookCell[];
}

export const COLAB_TEMPLATE_URL =
  "https://colab.research.google.com/github/skyportal/skyportal/blob/main/tools/source_notebook.ipynb";

const LOAD_CELL = String.raw`import base64
import gzip
import json
import os
from getpass import getpass

import pandas as pd
import requests

assert OBJ_ID, "Paste the cell copied from SkyPortal over the first code cell."


def api_token():
    """From Colab's Secrets panel, the SKYPORTAL_TOKEN variable, or a prompt."""
    try:
        from google.colab import userdata

        return userdata.get("SKYPORTAL_TOKEN")
    except Exception:
        return os.environ.get("SKYPORTAL_TOKEN") or getpass("SkyPortal API token: ")


def fetch(path, **params):
    response = requests.get(
        f"{HOST}/api/{path}",
        params=params,
        headers={"Authorization": f"token {TOKEN}"},
        timeout=300,
    )
    body = response.json()
    if body.get("status") != "success":
        raise RuntimeError(f"{path}: {body.get('message')}")
    return body["data"]


if SNAPSHOT and not REFRESH:
    data = json.loads(gzip.decompress(base64.b64decode(SNAPSHOT)))
else:
    TOKEN = api_token()
    data = {
        "source": fetch(f"sources/{OBJ_ID}"),
        "photometry": fetch(f"sources/{OBJ_ID}/photometry", format="both"),
        "spectra": fetch(f"sources/{OBJ_ID}/spectra")["spectra"],
        "annotations": fetch(f"sources/{OBJ_ID}/annotations"),
    }

source = data["source"]
photometry = pd.DataFrame(data["photometry"])
spectra = data["spectra"]
annotations = data["annotations"]
print(f"{OBJ_ID} at RA {source['ra']:.5f}, Dec {source['dec']:.5f}")
print(
    f"Photometry points: {len(photometry)}, spectra: {len(spectra)}, "
    f"annotations: {len(annotations)}"
)`;

const LIGHT_CURVE_CELL = String.raw`import matplotlib.pyplot as plt

if photometry.empty:
    print("No photometry.")
else:
    fig, ax = plt.subplots(figsize=(10, 5))
    for band, points in photometry.groupby("filter"):
        detections = points[points["mag"].notna()]
        limits = points[points["mag"].isna() & points["limiting_mag"].notna()]
        markers, *_ = ax.errorbar(
            detections["mjd"],
            detections["mag"],
            detections["magerr"],
            fmt="o",
            ms=4,
            label=band,
        )
        # Non-detections, at their limiting magnitude.
        ax.scatter(
            limits["mjd"],
            limits["limiting_mag"],
            marker="v",
            color=markers.get_color(),
            alpha=0.4,
        )
    ax.invert_yaxis()
    ax.set_xlabel("MJD")
    ax.set_ylabel("AB magnitude")
    ax.legend(ncol=2, fontsize="small")
    plt.show()`;

const SPECTRA_CELL = String.raw`import numpy as np

if not spectra:
    print("No spectra.")
else:
    fig, ax = plt.subplots(figsize=(10, 2 + 1.2 * len(spectra)))
    by_date = sorted(spectra, key=lambda spectrum: spectrum["observed_at"])
    for offset, spectrum in enumerate(by_date):
        flux = np.asarray(spectrum["fluxes"], dtype=float)
        ax.plot(
            spectrum["wavelengths"],
            flux / np.nanmedian(np.abs(flux)) + offset,
            lw=1,
            label=f"{spectrum['observed_at'][:10]} {spectrum['instrument_name']}",
        )
    ax.set_xlabel(r"Wavelength [$\AA$]")
    ax.set_ylabel("Flux / median + offset")
    ax.legend(fontsize="small")
    plt.show()`;

const ANNOTATIONS_CELL = String.raw`if annotations:
    display(
        pd.DataFrame(
            [
                {"origin": annotation["origin"], **annotation["data"]}
                for annotation in annotations
            ]
        ).set_index("origin")
    )
else:
    print("No annotations.")`;

const pythonString = (value: string) => JSON.stringify(value);

/** The first code cell: which source, and its saved data. */
export function sourceCell({
  host,
  objId,
  snapshot,
  savedAt,
}: SourceCellOptions): string {
  const lines = snapshot
    ? [
        `# Copied from SkyPortal. REFRESH = True reloads the data with your API token.`,
        `HOST = ${pythonString(host)}`,
        `OBJ_ID = ${pythonString(objId)}`,
        `REFRESH = False`,
        `# Data${savedAt ? ` saved ${savedAt}` : ""}, as gzip-compressed JSON in base64`,
        `SNAPSHOT = ${pythonString(snapshot)}`,
      ]
    : [
        `# Paste the cell copied from a SkyPortal source page's Notebook dialog over this one.`,
        `HOST = ${pythonString(host)}`,
        `OBJ_ID = ${pythonString(objId)}`,
        `REFRESH = False`,
        `SNAPSHOT = None`,
      ];
  return lines.join("\n");
}

// Lines keep their newlines, as Jupyter and ruff write them.
const asLines = (text: string) =>
  text
    ? text
        .split("\n")
        .map((line, i, all) => (i < all.length - 1 ? `${line}\n` : line))
    : [];

const markdown = (id: string, source: string): NotebookCell => ({
  cell_type: "markdown",
  id,
  metadata: {},
  source: asLines(source),
});

const code = (
  id: string,
  source: string,
  metadata: Record<string, unknown> = {},
): NotebookCell => ({
  cell_type: "code",
  id,
  metadata,
  source: asLines(source),
  execution_count: null,
  outputs: [],
});

/**
 * A notebook for one source, or with no snapshot and no source, the template
 * that the copied cell is pasted into.
 */
export function buildSourceNotebook(options: SourceCellOptions): Notebook {
  const { host, objId, snapshot } = options;
  const intro = snapshot
    ? [
        `# ${objId}`,
        "",
        `Data from [SkyPortal](${host}/source/${objId}), saved in the first code cell. Run all cells to plot it.`,
        "",
        `To reload newer data, set \`REFRESH = True\` in that cell. It then asks for an API token, from the Secrets panel in Colab (\`SKYPORTAL_TOKEN\`), the \`SKYPORTAL_TOKEN\` environment variable, or a prompt. Tokens are made on your [SkyPortal profile](${host}/profile).`,
      ]
    : [
        "# A SkyPortal source",
        "",
        "On a source page in SkyPortal, open **Notebook** and choose **Open in Colab**. That copies a cell with the source's data; paste it over the first code cell below, then run all cells.",
        "",
        "To reload newer data, set `REFRESH = True` in that cell. It then asks for an API token, from the Secrets panel in Colab (`SKYPORTAL_TOKEN`), the `SKYPORTAL_TOKEN` environment variable, or a prompt. Tokens are made on your SkyPortal profile page.",
      ];
  // The saved data is one long line, so the downloaded notebook hides it.
  const hidden = snapshot
    ? { cellView: "form", jupyter: { source_hidden: true } }
    : {};
  const firstCell = snapshot
    ? `#@title ${objId} from SkyPortal\n${sourceCell(options)}`
    : sourceCell(options);

  return {
    nbformat: 4,
    nbformat_minor: 5,
    metadata: {
      kernelspec: {
        display_name: "Python 3",
        language: "python",
        name: "python3",
      },
      language_info: { name: "python" },
    },
    cells: [
      markdown("intro", intro.join("\n")),
      code("source", firstCell, hidden),
      code("load", LOAD_CELL),
      markdown("light-curve-heading", "## Light curve"),
      code("light-curve", LIGHT_CURVE_CELL),
      markdown("spectra-heading", "## Spectra"),
      code("spectra", SPECTRA_CELL),
      markdown("annotations-heading", "## Annotations"),
      code("annotations", ANNOTATIONS_CELL),
      markdown(
        "analysis-heading",
        "## Your analysis\n\n`source` is the source as a dict, `photometry` a pandas DataFrame with AB magnitudes and fluxes, `spectra` a list of dicts with `wavelengths` and `fluxes`, and `annotations` a list of dicts.",
      ),
      code("analysis", ""),
    ],
  };
}

const toBase64 = (bytes: Uint8Array) => {
  let binary = "";
  // In chunks: String.fromCharCode takes a bounded number of arguments.
  for (let start = 0; start < bytes.length; start += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(start, start + 0x8000));
  }
  return btoa(binary);
};

const fromBase64 = (text: string) =>
  Uint8Array.from(atob(text), (character) => character.charCodeAt(0));

export async function encodeSnapshot(
  data: SourceNotebookData,
): Promise<string> {
  const stream = new Blob([JSON.stringify(data)])
    .stream()
    .pipeThrough(new CompressionStream("gzip"));
  return toBase64(new Uint8Array(await new Response(stream).arrayBuffer()));
}

export async function decodeSnapshot(
  snapshot: string,
): Promise<SourceNotebookData> {
  const stream = new Blob([fromBase64(snapshot)])
    .stream()
    .pipeThrough(new DecompressionStream("gzip"));
  return JSON.parse(await new Response(stream).text());
}

const sortKeys = (_key: string, value: unknown) =>
  value && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(
        Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1)),
      )
    : value;

/**
 * The notebook as an .ipynb file's text, written as Jupyter and ruff write it:
 * sorted keys, one-space indents and non-ASCII escaped.
 */
export const notebookText = (notebook: Notebook) =>
  `${JSON.stringify(notebook, sortKeys, 1).replace(
    /[\u0080-\uffff]/g,
    (character) =>
      `\\u${character.charCodeAt(0).toString(16).padStart(4, "0")}`,
  )}\n`;
