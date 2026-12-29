import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";
import { lighten } from "@mui/material/styles";

import { useCommentTarget } from "../../../contexts/CommentPanelContext";
import {
  useNotebookBridge,
  type NotebookCellInsertion,
} from "../../../contexts/NotebookBridgeContext";
import { useGetConfigQuery } from "../../../ducks/config";
import { useIsReadOnly } from "../../../ducks/profile";
import { download } from "../../../utils/download";
import Button from "../../Button";
import Spinner from "../../Spinner";
import softButtonsSx from "../../softButtons";
import NotebookAnalysesPanel from "./NotebookAnalysesPanel";
import NotebookCellView from "./NotebookCellView";
import {
  appendOutput,
  assistantContext,
  DATA_CELL,
  isEdited,
  loadResultsCode,
  missingSetup,
  newCell,
  SETUP_CELLS,
  toNotebook,
  toPageCells,
  type PageCell,
} from "./notebookCells";
import { PyodideKernel, type KernelStatus } from "./pyodideRunner";
import {
  buildSourceNotebook,
  notebookText,
  type Notebook,
} from "./sourceNotebook";
import { dataSummary, useNotebookData } from "./useNotebookData";

// Kept while the tab is open, so looking at the source and coming back does not
// lose the cells.
const drafts = new Map<string, PageCell[]>();

const STATUS_LABELS: Record<KernelStatus, string> = {
  not_started: "Python starts with the first cell you run",
  loading: "Starting Python…",
  idle: "Python is ready",
  running: "Running",
  error: "Python did not start",
};

interface SourceNotebookProps {
  objId: string;
  pyodideUrl: string;
}

const SourceNotebook = ({ objId, pyodideUrl }: SourceNotebookProps) => {
  const { prepared, error, reload } = useNotebookData(objId);
  const { registerNotebook } = useNotebookBridge();
  const [cells, setCells] = useState<PageCell[]>([]);
  const [showAnalyses, setShowAnalyses] = useState(false);
  const [status, setStatus] = useState<KernelStatus>("not_started");
  const [kernelError, setKernelError] = useState<string | null>(null);

  // Runs outlive renders, so they read and write the cells through a ref.
  const cellsRef = useRef<PageCell[]>([]);
  const kernelRef = useRef<PyodideKernel | null>(null);
  const statusRef = useRef<KernelStatus>("not_started");
  const readyRef = useRef(new Set<string>());
  const countRef = useRef(0);
  // Bumped by a restart, which ends the runs waiting in the queue.
  const sessionRef = useRef(0);
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const addedRef = useRef<string | null>(null);

  const update = useCallback((change: (cells: PageCell[]) => PageCell[]) => {
    cellsRef.current = change(cellsRef.current);
    setCells(cellsRef.current);
  }, []);

  const patch = useCallback(
    (id: string, change: (cell: PageCell) => Partial<PageCell>) =>
      update((current) =>
        current.map((cell) =>
          cell.id === id ? { ...cell, ...change(cell) } : cell,
        ),
      ),
    [update],
  );

  useEffect(() => {
    const kernel = new PyodideKernel(pyodideUrl);
    kernelRef.current = kernel;
    const stop = kernel.onStatus((next, message) => {
      statusRef.current = next;
      setStatus(next);
      setKernelError(message);
    });
    return () => {
      sessionRef.current += 1;
      stop();
      kernel.dispose();
      if (cellsRef.current.length) {
        drafts.set(
          objId,
          cellsRef.current.map((cell) => ({
            ...cell,
            state: "idle",
            count: null,
          })),
        );
      }
    };
  }, [objId, pyodideUrl]);

  const notebook = useMemo<Notebook | null>(
    () =>
      prepared &&
      buildSourceNotebook({
        host: window.location.origin,
        objId,
        snapshot: prepared.snapshot,
        savedAt: prepared.savedAt,
      }),
    [prepared, objId],
  );

  // New data replaces the saved data and leaves the other cells alone.
  useEffect(() => {
    if (!notebook) return;
    const fresh = toPageCells(notebook);
    const data = fresh.find((cell) => cell.id === DATA_CELL);
    readyRef.current.clear();
    update((current) => {
      const kept = current.length ? current : (drafts.get(objId) ?? fresh);
      return kept.map((cell) => (cell.id === DATA_CELL && data ? data : cell));
    });
  }, [notebook, objId, update]);

  const edited = isEdited(cells);
  useEffect(() => {
    if (!edited) return undefined;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [edited]);

  const runOne = useCallback(
    async (id: string, session: number) => {
      const kernel = kernelRef.current;
      const cell = cellsRef.current.find((one) => one.id === id);
      if (!kernel || cell?.cell_type !== "code") return true;
      let ok = true;
      patch(id, () => ({ state: "running", outputs: [], count: null }));
      await kernel.runCell(cell.source, (output) => {
        if (output.kind === "error") ok = false;
        patch(id, (now) => ({ outputs: appendOutput(now.outputs, output) }));
      });
      if (session !== sessionRef.current) return false;
      countRef.current += 1;
      const count = countRef.current;
      patch(id, () => ({ state: "idle", count }));
      if (ok && SETUP_CELLS.includes(id)) readyRef.current.add(id);
      return ok;
    },
    [patch],
  );

  const run = useCallback(
    (ids: string[]) => {
      const session = sessionRef.current;
      const mark = (some: string[], state: PageCell["state"]) =>
        update((current) =>
          current.map((cell) =>
            some.includes(cell.id) && cell.cell_type === "code"
              ? { ...cell, state }
              : cell,
          ),
        );
      mark(ids, "queued");
      queueRef.current = queueRef.current.then(async () => {
        if (session !== sessionRef.current) return;
        const order = [
          ...missingSetup(ids, cellsRef.current, readyRef.current),
          ...ids,
        ];
        for (const [index, id] of order.entries()) {
          const ok = await runOne(id, session);
          if (session !== sessionRef.current) return;
          if (!ok) {
            mark(order.slice(index + 1), "idle");
            return;
          }
        }
      });
    },
    [runOne, update],
  );

  const restart = () => {
    sessionRef.current += 1;
    readyRef.current.clear();
    countRef.current = 0;
    kernelRef.current?.dispose();
    update((current) =>
      current.map((cell) => ({ ...cell, state: "idle", count: null })),
    );
  };

  const add = useCallback(
    (cell: PageCell) => {
      addedRef.current = cell.id;
      update((current) => [...current, cell]);
    },
    [update],
  );

  useEffect(() => {
    if (!addedRef.current) return;
    document
      .querySelector(`[data-testid="notebook-cell-${addedRef.current}"]`)
      ?.scrollIntoView({ block: "center" });
    addedRef.current = null;
  }, [cells]);

  const loaded = cells.length > 0;
  useEffect(() => {
    if (!loaded) return undefined;
    return registerNotebook(objId, {
      getContext: () =>
        assistantContext(objId, statusRef.current, cellsRef.current),
      insertCell: ({ code, run: runNow }: NotebookCellInsertion) => {
        const cell = newCell("code", code);
        add(cell);
        if (runNow) run([cell.id]);
      },
    });
  }, [loaded, objId, registerNotebook, add, run]);

  const downloadNotebook = () => {
    if (!notebook) return;
    download(
      notebookText(toNotebook(notebook, cellsRef.current)),
      "application/x-ipynb+json",
      `${objId}.ipynb`,
    );
  };

  const summaries: Record<string, string | undefined> = {
    [DATA_CELL]: prepared
      ? `${dataSummary(prepared)}, saved ${prepared.savedAt}`
      : "Loading the data…",
    load: "Loads the data and defines the helper functions",
  };

  return (
    <Box sx={[softButtonsSx, { maxWidth: "70rem", mx: "auto" }]}>
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 1,
          mb: 1.5,
        }}
      >
        <Box>
          <Typography
            variant="h6"
            component="h1"
            sx={{
              overflowWrap: "anywhere",
              "& a": {
                color: (theme) =>
                  theme.palette.mode === "dark"
                    ? lighten(theme.palette.primary.main, 0.5)
                    : theme.palette.primary.main,
              },
            }}
          >
            Notebook for <Link to={`/source/${objId}`}>{objId}</Link>
          </Typography>
          <Typography
            variant="caption"
            color="text.secondary"
            data-testid="notebook-status"
          >
            {STATUS_LABELS[status]}
          </Typography>
        </Box>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
          <Button
            primary
            size="small"
            disabled={!notebook}
            onClick={() => run(cellsRef.current.map((cell) => cell.id))}
            data-testid="notebook-run-all"
          >
            Run all
          </Button>
          <Button
            secondary
            size="small"
            disabled={status === "not_started"}
            onClick={restart}
          >
            Restart Python
          </Button>
          <Button secondary size="small" disabled={!notebook} onClick={reload}>
            Reload data
          </Button>
          <Button
            secondary
            size="small"
            onClick={() => setShowAnalyses(!showAnalyses)}
            data-testid="notebook-toggle-analyses"
          >
            {showAnalyses ? "Hide analyses" : "Analyses"}
          </Button>
          <Button
            secondary
            size="small"
            disabled={!notebook}
            onClick={downloadNotebook}
            data-testid="notebook-page-download"
          >
            Download
          </Button>
        </Box>
      </Box>
      {error && (
        <Alert severity="error" sx={{ mb: 1.5 }}>
          {error}
        </Alert>
      )}
      {status === "error" && (
        <Alert severity="error" sx={{ mb: 1.5 }}>
          {kernelError ?? "Python could not be loaded."} Restart Python to try
          again.
        </Alert>
      )}
      {showAnalyses && (
        <NotebookAnalysesPanel
          objId={objId}
          onLoadResults={({ id, serviceName }) => {
            const cell = newCell("code", loadResultsCode(id, serviceName));
            add(cell);
            run([cell.id]);
          }}
        />
      )}
      {!loaded && !error && (
        <Skeleton variant="rounded" height="24rem" sx={{ borderRadius: 3 }} />
      )}
      {loaded && (
        <Paper
          elevation={0}
          sx={(theme) => ({
            display: "flex",
            flexDirection: "column",
            gap: 2,
            p: { xs: 1, sm: 2 },
            borderRadius: 3,
            border: 1,
            borderColor: "divider",
            bgcolor:
              theme.palette.mode === "light"
                ? "common.white"
                : "background.paper",
          })}
        >
          {cells.map((cell) => (
            <NotebookCellView
              key={cell.id}
              objId={objId}
              cell={cell}
              summary={summaries[cell.id]}
              locked={cell.id === DATA_CELL}
              onChange={(source) => {
                if (SETUP_CELLS.includes(cell.id)) {
                  readyRef.current.delete(cell.id);
                }
                patch(cell.id, () => ({ source }));
              }}
              onRun={() => run([cell.id])}
              onDelete={() =>
                update((current) =>
                  current.filter((other) => other.id !== cell.id),
                )
              }
            />
          ))}
          <Box sx={{ display: "flex", gap: 1, pl: { xs: 0, sm: "2.75rem" } }}>
            <Button
              size="small"
              onClick={() => add(newCell("code"))}
              data-testid="notebook-add-code"
            >
              Add code
            </Button>
            <Button size="small" onClick={() => add(newCell("markdown"))}>
              Add text
            </Button>
          </Box>
        </Paper>
      )}
    </Box>
  );
};

const SourceNotebookPage = () => {
  const { id = "" } = useParams();
  const { data: config } = useGetConfigQuery();
  const isReadOnly = useIsReadOnly();
  useCommentTarget(!isReadOnly && id ? { type: "source", id } : null);

  if (!config) return <Spinner />;
  if (config["notebookEnabled"] !== true) {
    return (
      <Typography>
        Notebooks do not run in the browser here. Download one from the{" "}
        <Link to={`/source/${id}`}>source page</Link>.
      </Typography>
    );
  }
  return (
    <SourceNotebook
      key={id}
      objId={id}
      pyodideUrl={config["notebookPyodideUrl"] as string}
    />
  );
};

export default SourceNotebookPage;
