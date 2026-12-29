import { useNavigate } from "react-router-dom";

import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { useGetConfigQuery } from "../../../ducks/config";
import { useAppDispatch } from "../../../types/hooks";
import { download } from "../../../utils/download";
import Button from "../../Button";
import {
  buildSourceNotebook,
  COLAB_TEMPLATE_URL,
  notebookText,
  sourceCell,
} from "./sourceNotebook";
import { dataSummary, useNotebookData } from "./useNotebookData";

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
  const navigate = useNavigate();
  const { prepared, error } = useNotebookData(objId, open);
  const inBrowser = useGetConfigQuery().data?.["notebookEnabled"] === true;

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
              {dataSummary(prepared)}, saved in the notebook ({size}). It plots
              them and leaves room for your own analysis.
            </Typography>
            {inBrowser && (
              <Typography variant="body2" color="text.secondary" gutterBottom>
                <b>Run in browser</b> opens it here. Python runs on your own
                computer, so the first cell takes a few seconds to start.
              </Typography>
            )}
            <Typography variant="body2" color="text.secondary" gutterBottom>
              <b>Open in Colab</b> copies a cell with the data and opens the
              SkyPortal notebook in Google Colab: paste the cell over the first
              code cell, then run all cells. Colab runs on Google&apos;s
              servers, so the data goes there with the cell.
            </Typography>
            <Typography variant="body2" color="text.secondary">
              To reload newer data in a downloaded notebook, set{" "}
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
          primary={!inBrowser}
          secondary={inBrowser}
          disabled={!prepared}
          onClick={downloadNotebook}
          data-testid="notebook-download"
        >
          Download notebook
        </Button>
        {inBrowser && (
          <Button
            primary
            onClick={() => navigate(`/source/${objId}/notebook`)}
            data-testid="notebook-run-in-browser"
          >
            Run in browser
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
};

export default SourceNotebookDialog;
