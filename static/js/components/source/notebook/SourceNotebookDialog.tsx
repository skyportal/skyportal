import { useEffect, useState } from "react";

import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { GET } from "../../../API";
import { useAppDispatch } from "../../../types/hooks";
import { download } from "../../../utils/download";
import Button from "../../Button";
import {
  buildSourceNotebook,
  COLAB_TEMPLATE_URL,
  encodeSnapshot,
  notebookText,
  sourceCell,
  type SourceNotebookData,
} from "./sourceNotebook";

const FETCH_NOTEBOOK_DATA = "skyportal/FETCH_SOURCE_NOTEBOOK_DATA";

const count = (n: number, noun: string, plural = `${noun}s`) =>
  `${n} ${n === 1 ? noun : plural}`;

interface Prepared {
  data: SourceNotebookData;
  snapshot: string;
  savedAt: string;
}

interface SourceNotebookDialogProps {
  objId: string;
  open: boolean;
  onClose: () => void;
}

const SourceNotebookDialog = ({
  objId,
  open,
  onClose,
}: SourceNotebookDialogProps) => {
  const dispatch = useAppDispatch();
  const [prepared, setPrepared] = useState<Prepared | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setPrepared(null);
    setError(null);

    const get = async (path: string, params?: Record<string, unknown>) => {
      const result: any = await dispatch(
        GET(`/api/sources/${objId}${path}`, FETCH_NOTEBOOK_DATA, params),
      );
      if (result.status !== "success") {
        throw new Error(result.message ?? `Could not load ${path}`);
      }
      return result.data;
    };

    (async () => {
      try {
        const [source, photometry, spectra, annotations] = await Promise.all([
          get(""),
          get("/photometry", { format: "both" }),
          get("/spectra"),
          get("/annotations"),
        ]);
        const data = {
          source,
          photometry,
          spectra: spectra.spectra,
          annotations,
        };
        const snapshot = await encodeSnapshot(data);
        const savedAt = `${new Date().toISOString().slice(0, 16).replace("T", " ")} UTC`;
        if (!cancelled) setPrepared({ data, snapshot, savedAt });
      } catch (e: any) {
        if (!cancelled) setError(e.message);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, objId, dispatch]);

  const options = prepared && {
    host: window.location.origin,
    objId,
    snapshot: prepared.snapshot,
    savedAt: prepared.savedAt,
  };

  const downloadNotebook = () => {
    if (!options) return;
    download(
      notebookText(buildSourceNotebook(options)),
      "application/x-ipynb+json",
      `${objId}.ipynb`,
    );
  };

  const openInColab = () => {
    if (!options) return;
    // Started before the new tab takes focus, which the clipboard needs.
    navigator.clipboard.writeText(sourceCell(options)).then(
      () =>
        dispatch(
          showNotification(
            `Copied the cell for ${objId}. In Colab, paste it over the first code cell, then run all cells.`,
            "info",
          ),
        ),
      () =>
        dispatch(
          showNotification(
            "Could not copy the cell; download the notebook and upload it to Colab instead.",
            "error",
          ),
        ),
    );
    window.open(COLAB_TEMPLATE_URL, "_blank", "noopener");
  };

  const bytes = prepared?.snapshot.length ?? 0;
  const size =
    bytes < 1e6
      ? `${Math.ceil(bytes / 1e3)} kB`
      : `${(bytes / 1e6).toFixed(1)} MB`;

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Notebook for {objId}</DialogTitle>
      <DialogContent>
        {error && <Typography color="error">{error}</Typography>}
        {!error && !prepared && (
          <Typography sx={{ display: "flex", gap: 1, alignItems: "center" }}>
            <CircularProgress size={18} /> Gathering the data…
          </Typography>
        )}
        {prepared && (
          <>
            <Typography gutterBottom data-testid="notebook-summary">
              {count(prepared.data.photometry.length, "photometry point")},{" "}
              {count(prepared.data.spectra.length, "spectrum", "spectra")} and{" "}
              {count(prepared.data.annotations.length, "annotation")}, saved in
              the notebook ({size}). It plots them and leaves room for your own
              analysis.
            </Typography>
            <Typography variant="body2" color="text.secondary" gutterBottom>
              <b>Open in Colab</b> copies a cell with the data and opens the
              SkyPortal notebook in Google Colab: paste the cell over the first
              code cell, then run all cells. Colab runs on Google&apos;s
              servers, so the data goes there with the cell.
            </Typography>
            <Typography variant="body2" color="text.secondary">
              To reload newer data inside the notebook, set{" "}
              <code>REFRESH = True</code>; it then asks for an API token from
              your profile page.
            </Typography>
          </>
        )}
      </DialogContent>
      <DialogActions>
        <Button secondary onClick={onClose}>
          Close
        </Button>
        <Button
          secondary
          disabled={!prepared}
          onClick={openInColab}
          data-testid="notebook-colab"
        >
          Open in Colab
        </Button>
        <Button
          primary
          disabled={!prepared}
          onClick={downloadNotebook}
          data-testid="notebook-download"
        >
          Download notebook
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default SourceNotebookDialog;
