import type {
  NotebookCellContext,
  NotebookContextSnapshot,
} from "../../../contexts/NotebookBridgeContext";
import { summarizeOutputsForAssistant, type CellOutput } from "./pyodideRunner";
import { asLines, type Notebook, type NotebookCell } from "./sourceNotebook";

export interface PageCell {
  id: string;
  cell_type: "markdown" | "code";
  source: string;
  // What the notebook came with; null for a cell added here.
  original: string | null;
  outputs: CellOutput[];
  count: number | null;
  state: "idle" | "queued" | "running";
}

// The cells every other one depends on: the saved data, then the helpers.
export const DATA_CELL = "source";
export const SETUP_CELLS: readonly string[] = [DATA_CELL, "load"];
const INTRO_CELL = "intro";

export const newCell = (
  cell_type: PageCell["cell_type"],
  source = "",
): PageCell => ({
  id: crypto.randomUUID(),
  cell_type,
  source,
  original: null,
  outputs: [],
  count: null,
  state: "idle",
});

/** The page's cells. The intro explains the downloaded file, so it is left out. */
export const toPageCells = (notebook: Notebook): PageCell[] =>
  notebook.cells
    .filter((cell) => cell.id !== INTRO_CELL)
    .map((cell) => {
      const source = cell.source.join("");
      return {
        ...newCell(cell.cell_type, source),
        id: cell.id,
        original: source,
      };
    });

export const isEdited = (cells: PageCell[]) =>
  cells.some(
    (cell) => cell.id !== DATA_CELL && cell.source !== (cell.original ?? ""),
  );

/** Which cells to run first so that `ids` find the data and helpers defined. */
export const missingSetup = (
  ids: string[],
  cells: PageCell[],
  ready: ReadonlySet<string>,
) =>
  ids.includes(DATA_CELL)
    ? []
    : SETUP_CELLS.filter(
        (id) =>
          !ids.includes(id) &&
          !ready.has(id) &&
          cells.some((cell) => cell.id === id),
      );

/** Add an output, joining text that arrives in pieces on the same stream. */
export const appendOutput = (
  outputs: CellOutput[],
  output: CellOutput,
): CellOutput[] => {
  const last = outputs[outputs.length - 1];
  if (
    output.kind === "stream" &&
    last?.kind === "stream" &&
    last.stream === output.stream
  ) {
    return [
      ...outputs.slice(0, -1),
      { ...last, text: last.text + output.text },
    ];
  }
  return [...outputs, output];
};

const nbformatOutput = (
  output: CellOutput,
  count: number | null,
): Record<string, unknown>[] => {
  switch (output.kind) {
    case "stream":
      return [
        {
          name: output.stream,
          output_type: "stream",
          text: asLines(output.text),
        },
      ];
    case "image":
      return [
        {
          data: { "image/png": output.data },
          metadata: {},
          output_type: "display_data",
        },
      ];
    case "text":
      return [
        {
          data: { "text/plain": asLines(output.text) },
          execution_count: count,
          metadata: {},
          output_type: "execute_result",
        },
      ];
    case "table":
      return [
        {
          data: {
            "text/plain": asLines(
              [output.columns, ...output.rows]
                .map((row) => row.join("\t"))
                .join("\n"),
            ),
          },
          metadata: {},
          output_type: "display_data",
        },
      ];
    case "error":
      return [
        {
          ename: output.ename,
          evalue: output.evalue,
          output_type: "error",
          traceback: output.traceback.split("\n"),
        },
      ];
    default:
      return [];
  }
};

/** The notebook as edited and run here, to download. */
export const toNotebook = (base: Notebook, cells: PageCell[]): Notebook => ({
  ...base,
  cells: [
    ...base.cells.filter((cell) => cell.id === INTRO_CELL),
    ...cells.map((cell): NotebookCell => {
      const metadata =
        base.cells.find(({ id }) => id === cell.id)?.metadata ?? {};
      const common = { id: cell.id, metadata, source: asLines(cell.source) };
      return cell.cell_type === "markdown"
        ? { cell_type: "markdown", ...common }
        : {
            cell_type: "code",
            ...common,
            execution_count: cell.count,
            outputs: cell.outputs.flatMap((output) =>
              nbformatOutput(output, cell.count),
            ),
          };
    }),
  ],
});

const CONTEXT_CHARS = 800;
const clip = (text: string) =>
  text.length > CONTEXT_CHARS ? `${text.slice(0, CONTEXT_CHARS)}…` : text;
// The end of a traceback names the error.
const clipStart = (text: string) =>
  text.length > CONTEXT_CHARS ? `…${text.slice(-CONTEXT_CHARS)}` : text;

/** What the assistant is told: cells someone wrote, changed or ran, not the setup. */
export const assistantContext = (
  objId: string,
  kernelStatus: string,
  cells: PageCell[],
): NotebookContextSnapshot => ({
  obj_id: objId,
  kernel_status: kernelStatus,
  cells: cells
    .filter((cell) => {
      if (cell.outputs.some((output) => output.kind === "error")) return true;
      if (SETUP_CELLS.includes(cell.id)) return false;
      return (
        cell.source !== (cell.original ?? "") ||
        (cell.cell_type === "code" && cell.outputs.length > 0)
      );
    })
    .map((cell): NotebookCellContext => {
      const { output, error } = summarizeOutputsForAssistant(cell.outputs);
      return {
        cell_type: cell.cell_type,
        source: SETUP_CELLS.includes(cell.id)
          ? `(the notebook's ${cell.id} cell)`
          : clip(cell.source),
        ...(output ? { output: clip(output) } : {}),
        ...(error ? { error: clipStart(error) } : {}),
      };
    }),
});

export const loadResultsCode = (analysisId: number, serviceName: string) =>
  `# Results of ${serviceName.replace(/\s+/g, " ")}, analysis ${analysisId}\n` +
  `results_${analysisId} = get_analysis_results(${analysisId})\n` +
  `results_${analysisId}`;
