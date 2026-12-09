import { useState } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import { useAddTNSMutation, useUpdateSourceMutation } from "../../ducks/source";
import EditDialog, { emptyChipSx } from "./EditDialog";

interface TNSRequest {
  status: "pending" | "processing" | "found" | "not_found" | "error";
  radius: number;
  tns_name?: string | null;
  error?: string | null;
  modified: string;
}

interface SourceTNSAssociationProps {
  sourceId: string;
  name?: string | null;
  tnsRequest?: TNSRequest | null;
  readOnly?: boolean;
}

const tnsUrl = (name: string) =>
  `https://www.wis-tns.org/object/${name.trim().split(/\s+/).pop()}`;

const requestResult = (request?: TNSRequest | null) => {
  if (request?.status === "not_found") {
    const date = request.modified.slice(0, 10);
    return request.tns_name
      ? `${request.tns_name} not found on TNS (${date})`
      : `No TNS object within ${request.radius}″ (${date})`;
  }
  if (request?.status === "error") {
    return `TNS search failed: ${request.error || "unknown error"}`;
  }
  return null;
};

const SourceTNSAssociation = ({
  sourceId,
  name,
  tnsRequest,
  readOnly = false,
}: SourceTNSAssociationProps) => {
  const dispatch = useAppDispatch();
  const [updateSource] = useUpdateSourceMutation();
  const [addTNS] = useAddTNSMutation();
  const [open, setOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [radius, setRadius] = useState("2");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const trimmed = newName.trim().replace(/\s+/g, " ");
  const searching =
    tnsRequest?.status === "pending" || tnsRequest?.status === "processing";
  const result = requestResult(tnsRequest);
  const busy = isSubmitting || searching;

  const queue = async (formData: Record<string, any>, message: string) => {
    setIsSubmitting(true);
    const response = await addTNS({ id: sourceId, formData });
    setIsSubmitting(false);
    if ("error" in response) return;
    dispatch(showNotification(message));
    setOpen(false);
  };

  const clear = async () => {
    setIsSubmitting(true);
    const response = await updateSource({
      id: sourceId,
      payload: { tns_name: null, tns_info: null },
    });
    setIsSubmitting(false);
    if ("error" in response) return;
    dispatch(showNotification("Source TNS name successfully cleared."));
    setOpen(false);
  };

  const link = name
    ? {
        component: "a" as const,
        href: tnsUrl(name),
        target: "_blank",
        rel: "noopener noreferrer",
        clickable: true,
      }
    : {};

  return (
    <>
      <Tooltip title={searching ? "Searching TNS" : (result ?? "")}>
        <Chip
          size="small"
          data-testid="tnsNameChip"
          variant={name ? "filled" : "outlined"}
          sx={name ? undefined : emptyChipSx}
          label={name || "None"}
          icon={
            searching ? (
              <CircularProgress
                size={12}
                data-testid="tnsSearchInProgress"
                sx={{ ml: "6px !important" }}
              />
            ) : undefined
          }
          {...(readOnly
            ? link
            : {
                onClick: () => {
                  setNewName(name ?? "");
                  setOpen(true);
                },
              })}
        />
      </Tooltip>
      <EditDialog
        open={open}
        onClose={() => setOpen(false)}
        title="TNS"
        leftAction={
          name && (
            <Button
              secondary
              onClick={clear}
              disabled={busy}
              data-testid="clearTNSNameButton"
            >
              Clear
            </Button>
          )
        }
        actions={
          <Button
            primary
            onClick={() =>
              queue({ tns_name: trimmed }, `Checking ${trimmed} on TNS`)
            }
            disabled={busy || !trimmed || trimmed === name}
            data-testid="updateTNSNameSubmitButton"
          >
            Save
          </Button>
        }
      >
        <TextField
          data-testid="updateTNSNameTextfield"
          size="small"
          label="TNS name"
          placeholder="SN 2024ykl"
          helperText="Checked on TNS before it is saved"
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          autoFocus
          fullWidth
        />
        {name && (
          <Button
            size="small"
            sx={{ alignSelf: "flex-start", mt: -1 }}
            href={tnsUrl(name)}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open on TNS
          </Button>
        )}
        <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>
          <TextField
            data-testid="tnsSearchRadiusTextfield"
            size="small"
            type="number"
            label="Search radius (arcsec)"
            value={radius}
            onChange={(e) => setRadius(e.target.value)}
            fullWidth
          />
          <Button
            secondary
            sx={{ flexShrink: 0 }}
            onClick={() =>
              queue({ radius: Number(radius) }, "Searching TNS around source")
            }
            disabled={busy || !(Number(radius) > 0)}
            data-testid="tnsSearchButton"
          >
            Search TNS
          </Button>
        </Box>
        {searching && (
          <Typography variant="body2" sx={{ color: "text.secondary" }}>
            Searching TNS
          </Typography>
        )}
        {result && (
          <Typography
            variant="body2"
            data-testid="tnsSearchResult"
            sx={{
              color:
                tnsRequest?.status === "error"
                  ? "error.main"
                  : "text.secondary",
            }}
          >
            {result}
          </Typography>
        )}
      </EditDialog>
    </>
  );
};

export default SourceTNSAssociation;
