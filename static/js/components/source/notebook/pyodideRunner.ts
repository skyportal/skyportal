// Client-side Python execution in a Web Worker using Pyodide (WebAssembly).
// A Blob worker needs no bundler entry and shares the page's origin, so cells
// read the API as the signed-in user; workerGuard limits it to that.
import { WORKER_GUARD, workerPolicy } from "./workerGuard";

export type KernelStatus =
  "not_started" | "loading" | "idle" | "running" | "error";

export interface StreamOutput {
  kind: "stream";
  stream: "stdout" | "stderr";
  text: string;
}

export interface ImageOutput {
  kind: "image";
  mime: "image/png";
  data: string;
}

export interface TableOutput {
  kind: "table";
  columns: string[];
  rows: string[][];
  truncated?: boolean;
}

export interface TextOutput {
  kind: "text";
  text: string;
}

export interface ErrorOutput {
  kind: "error";
  ename: string;
  evalue: string;
  traceback: string;
}

export interface ActionOutput {
  kind: "action";
  actionId: string;
  action: "run_analysis" | "upload_analysis";
  obj_id: string;
  analysis_service_id: number;
  service_name: string;
  payload: Record<string, any>;
}

export type CellOutput =
  | StreamOutput
  | ImageOutput
  | TableOutput
  | TextOutput
  | ErrorOutput
  | ActionOutput;

export const DEFAULT_PYODIDE_URL =
  "https://cdn.jsdelivr.net/pyodide/v0.27.5/full/";

export function normalizePyodideUrl(url?: string | null): string {
  const trimmed = (url || DEFAULT_PYODIDE_URL).trim();
  const directory = trimmed.endsWith("/") ? trimmed : `${trimmed}/`;
  // A Blob worker has no base URL to resolve a self-hosted path against.
  return directory.startsWith("/") && typeof window !== "undefined"
    ? new URL(directory, window.location.origin).href
    : directory;
}

const PYTHON_BOOTSTRAP = String.raw`
import ast
import base64
import io
import json
import sys
import traceback

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


class _StreamWriter:
    def __init__(self, name):
        self._name = name

    def write(self, text):
        if text:
            _emit_output({"kind": "stream", "stream": self._name, "text": str(text)})
        return len(text)

    def flush(self):
        pass


def _show(*args, **kwargs):
    for fig_num in plt.get_fignums():
        fig = plt.figure(fig_num)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        _emit_output({"kind": "image", "mime": "image/png", "data": encoded})
    plt.close("all")


plt.show = _show


def _format_cell_value(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.10g}"
    text = str(value)
    return text if len(text) <= 200 else text[:197] + "..."


def _display_object(obj):
    if obj is None:
        return
    if isinstance(obj, pd.DataFrame):
        max_rows = 100
        truncated = len(obj) > max_rows
        shown = obj.head(max_rows)
        index_name = shown.index.name or ""
        columns = ([str(index_name)] if shown.index.name is not None or not isinstance(shown.index, pd.RangeIndex) else []) + [
            str(col) for col in shown.columns
        ]
        include_index = shown.index.name is not None or not isinstance(shown.index, pd.RangeIndex)
        rows = []
        for idx, row in shown.iterrows():
            values = ([_format_cell_value(idx)] if include_index else []) + [
                _format_cell_value(v) for v in row.tolist()
            ]
            rows.append(values)
        _emit_output(
            {
                "kind": "table",
                "columns": columns,
                "rows": rows,
                "truncated": truncated,
            }
        )
        return
    _emit_output({"kind": "text", "text": repr(obj)})


def display(*objs):
    for obj in objs:
        _display_object(obj)


def _skyportal_fetch(method, path, params=None):
    if str(method).upper() != "GET":
        raise PermissionError(
            "Direct mutating API requests are disabled in the browser kernel; "
            "use run_analysis() or upload_analysis() to confirm via the UI."
        )
    params_json = json.dumps(params or {})
    raw = _js_sync_get(str(path), params_json)
    body = json.loads(raw)
    if body.get("status") != "success":
        raise RuntimeError(f"{path}: {body.get('message') or 'request failed'}")
    return body["data"]


def _skyportal_propose_action(action, detail):
    payload_json = json.dumps(detail)
    action_id = _js_propose_action(str(action), payload_json)
    service_name = detail.get("service_name") or detail.get("analysis_service_id")
    print(
        f"Prepared {action} for {service_name}. "
        "Review the parameters below and click Approve to submit."
    )
    return {
        "status": "awaiting_approval",
        "action_id": action_id,
        "action": action,
        "service": service_name,
    }


_USER_NS = {
    "__name__": "__main__",
    "display": display,
    "_skyportal_fetch": _skyportal_fetch,
    "_skyportal_propose_action": _skyportal_propose_action,
}


def _run_cell(code):
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = _StreamWriter("stdout")
    sys.stderr = _StreamWriter("stderr")
    try:
        tree = ast.parse(code, filename="<notebook>", mode="exec")
        last_expr = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last_expr = ast.Expression(tree.body.pop().value)
        if tree.body:
            exec(compile(tree, "<notebook>", "exec"), _USER_NS)
        if last_expr is not None:
            result = eval(compile(last_expr, "<notebook>", "eval"), _USER_NS)
            if result is not None:
                _display_object(result)
        if plt.get_fignums():
            _show()
    except (Exception, SystemExit) as exc:
        plt.close("all")
        # Start at the cell's own frame, below the ones of this runner.
        frame = exc.__traceback__
        while frame and frame.tb_frame.f_code.co_filename != "<notebook>":
            frame = frame.tb_next
        tb = "".join(traceback.format_exception(type(exc), exc, frame))
        _emit_output(
            {
                "kind": "error",
                "ename": type(exc).__name__,
                "evalue": str(exc),
                "traceback": tb,
            }
        )
    finally:
        sys.stdout = old_out
        sys.stderr = old_err
`;

export function buildPyodideWorkerScript(
  pyodideUrl: string,
  origin: string,
): string {
  const baseUrl = normalizePyodideUrl(pyodideUrl);
  // eval only works in a worker that did not inherit workerPolicy.
  // In a function, so a cell cannot reach these bindings through js.eval.
  return `
(() => {
${WORKER_GUARD}
const PYODIDE_URL = ${JSON.stringify(baseUrl)};
const API_ORIGIN = ${JSON.stringify(origin)};
const BOOTSTRAP = ${JSON.stringify(PYTHON_BOOTSTRAP)};
let confined = false;
try {
  self.eval("");
} catch (_) {
  confined = true;
}
if (!confined) throw new Error("This browser cannot isolate notebook cells.");
installGuard(self, API_ORIGIN, PYODIDE_URL);

let pyodide = null;
let activeRunId = null;
let actionCounter = 0;

function emitOutput(output) {
  self.postMessage({ type: "output", id: activeRunId, output });
}

function jsSyncGet(path, paramsJson) {
  const cleanPath = String(path).replace(/^\\/+/, "");
  const url = new URL(API_ORIGIN + "/api/" + cleanPath);
  const params = JSON.parse(paramsJson || "{}");
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      url.searchParams.set(key, String(value));
    }
  }
  const xhr = new XMLHttpRequest();
  xhr.open("GET", url.toString(), false);
  xhr.withCredentials = true;
  xhr.setRequestHeader("Accept", "application/json");
  xhr.send(null);
  if (xhr.status < 200 || xhr.status >= 300) {
    let message = "HTTP " + xhr.status;
    try {
      const parsed = JSON.parse(xhr.responseText);
      if (parsed && parsed.message) message = parsed.message;
    } catch (_) {}
    throw new Error(message);
  }
  return xhr.responseText;
}

function jsProposeAction(action, detailJson) {
  const detail = JSON.parse(detailJson || "{}");
  actionCounter += 1;
  const actionId = "act-" + Date.now() + "-" + actionCounter;
  emitOutput({
    kind: "action",
    actionId,
    action,
    obj_id: detail.obj_id,
    analysis_service_id: detail.analysis_service_id,
    service_name: String(detail.service_name || detail.analysis_service_id || ""),
    payload: detail.payload || {},
  });
  return actionId;
}

async function ensureReady() {
  if (pyodide) return pyodide;
  self.postMessage({ type: "status", status: "loading" });
  importScripts(PYODIDE_URL + "pyodide.js");
  const py = await loadPyodide({ indexURL: PYODIDE_URL });
  await py.loadPackage(["numpy", "pandas", "matplotlib"]);
  py.globals.set("_emit_output", (proxy) => {
    const obj = proxy && typeof proxy.toJs === "function"
      ? proxy.toJs({ dict_converter: Object.fromEntries })
      : proxy;
    emitOutput(obj);
  });
  py.globals.set("_js_sync_get", jsSyncGet);
  py.globals.set("_js_propose_action", jsProposeAction);
  await py.runPythonAsync(BOOTSTRAP);
  pyodide = py;
  self.postMessage({ type: "status", status: "idle" });
  return pyodide;
}

async function handle(msg) {
  if (msg.type === "run") {
    activeRunId = msg.id;
    try {
      const py = await ensureReady();
      self.postMessage({ type: "status", status: "running" });
      try {
        await py.loadPackagesFromImports(msg.code);
      } catch (_) {
        // Non-Pyodide or user-local imports fail naturally inside Python.
      }
      const runCell = py.globals.get("_run_cell");
      runCell(msg.code);
      self.postMessage({ type: "done", id: msg.id });
      self.postMessage({ type: "status", status: "idle" });
    } catch (err) {
      emitOutput({
        kind: "error",
        ename: "KernelError",
        evalue: err && err.message ? err.message : String(err),
        traceback: err && err.stack ? err.stack : String(err),
      });
      self.postMessage({ type: "done", id: msg.id });
      self.postMessage(
        pyodide
          ? { type: "status", status: "idle" }
          : { type: "status", status: "error", error: String((err && err.message) || err) }
      );
    } finally {
      activeRunId = null;
    }
  }
}

// One at a time: loading and package installs are asynchronous, and two cells
// must not share activeRunId.
let queue = Promise.resolve();
self.onmessage = (event) => {
  queue = queue.then(() => handle(event.data));
};
})();
`;
}

interface PendingRun {
  resolve: () => void;
  onOutput: (output: CellOutput) => void;
}

export class PyodideKernel {
  private frame: HTMLIFrameElement | null = null;
  private worker: Promise<Worker> | null = null;
  private status: KernelStatus = "not_started";
  private lastError: string | null = null;
  private statusListeners = new Set<
    (status: KernelStatus, error: string | null) => void
  >();
  private pending = new Map<number, PendingRun>();
  private nextId = 1;
  private pyodideUrl: string;
  private origin: string;

  constructor(pyodideUrl?: string | null, origin?: string) {
    this.pyodideUrl = normalizePyodideUrl(pyodideUrl);
    this.origin =
      origin ?? (typeof window !== "undefined" ? window.location.origin : "");
  }

  getStatus(): KernelStatus {
    return this.status;
  }

  getError(): string | null {
    return this.lastError;
  }

  onStatus(
    listener: (status: KernelStatus, error: string | null) => void,
  ): () => void {
    this.statusListeners.add(listener);
    listener(this.status, this.lastError);
    return () => {
      this.statusListeners.delete(listener);
    };
  }

  private setStatus(status: KernelStatus, error: string | null = null) {
    this.status = status;
    this.lastError = error;
    for (const listener of this.statusListeners) {
      listener(status, error);
    }
  }

  private async startWorker(): Promise<Worker> {
    // A Blob worker inherits the policy of the document that creates it.
    const frame = document.createElement("iframe");
    this.frame = frame;
    frame.hidden = true;
    frame.srcdoc = `<meta http-equiv="Content-Security-Policy" content="${workerPolicy(this.origin, this.pyodideUrl)}">`;
    await new Promise((resolve) => {
      frame.onload = resolve;
      document.body.append(frame);
    });
    const scope = frame.contentWindow as Window & typeof globalThis;
    const script = buildPyodideWorkerScript(this.pyodideUrl, this.origin);
    const blob = new scope.Blob([script], { type: "text/javascript" });
    const worker = new scope.Worker(scope.URL.createObjectURL(blob));
    worker.onmessage = (event: MessageEvent) => {
      const msg = event.data;
      if (msg.type === "status") {
        this.setStatus(msg.status, msg.error ?? null);
      } else if (msg.type === "output") {
        const entry = this.pending.get(msg.id);
        entry?.onOutput(msg.output);
      } else if (msg.type === "done") {
        const entry = this.pending.get(msg.id);
        if (entry) {
          this.pending.delete(msg.id);
          entry.resolve();
        }
      }
    };
    worker.onerror = (err) => {
      const message = err.message || "Pyodide worker failed";
      this.setStatus("error", message);
      for (const [, entry] of this.pending) {
        entry.onOutput({
          kind: "error",
          ename: "WorkerError",
          evalue: message,
          traceback: message,
        });
        entry.resolve();
      }
      this.pending.clear();
    };
    return worker;
  }

  runCell(code: string, onOutput: (output: CellOutput) => void): Promise<void> {
    this.worker ??= this.startWorker();
    const { worker } = this;
    if (this.status === "not_started") this.setStatus("loading");
    const id = this.nextId++;
    return new Promise((resolve) => {
      this.pending.set(id, { resolve, onOutput });
      worker.then((w) => w.postMessage({ type: "run", id, code }));
    });
  }

  dispose(): void {
    this.frame?.remove();
    this.frame = null;
    this.worker = null;
    for (const [, entry] of this.pending) {
      entry.resolve();
    }
    this.pending.clear();
    this.setStatus("not_started");
  }
}

export function summarizeOutputsForAssistant(outputs: CellOutput[]): {
  output?: string;
  error?: string;
} {
  const stdoutParts: string[] = [];
  const errorParts: string[] = [];
  for (const out of outputs) {
    if (out.kind === "stream") {
      stdoutParts.push(out.text);
    } else if (out.kind === "text") {
      stdoutParts.push(out.text);
    } else if (out.kind === "table") {
      const header = out.columns.join(" | ");
      const preview = out.rows
        .slice(0, 5)
        .map((r) => r.join(" | "))
        .join("\n");
      stdoutParts.push(
        `[Table ${out.rows.length} rows]\n${header}\n${preview}`,
      );
    } else if (out.kind === "image") {
      stdoutParts.push("[Plot image]");
    } else if (out.kind === "action") {
      stdoutParts.push(
        `[Pending ${out.action} for ${out.service_name} (service ${out.analysis_service_id})]`,
      );
    } else if (out.kind === "error") {
      errorParts.push(out.traceback || `${out.ename}: ${out.evalue}`);
    }
  }
  const output = stdoutParts.join("\n").trim();
  const error = errorParts.join("\n").trim();
  return {
    ...(output ? { output } : {}),
    ...(error ? { error } : {}),
  };
}
