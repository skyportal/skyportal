import { useState } from "react";
import EditIcon from "@mui/icons-material/Edit";
import ReactJson from "react-json-view";
import { useTheme } from "@mui/material/styles";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Link from "@mui/material/Link";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import { useAddTNSMutation, useUpdateSourceMutation } from "../../ducks/source";
import EditDialog, { emptyChipSx, nameLinkSx } from "./EditDialog";

interface TNSRequest {
  status: "pending" | "processing" | "found" | "not_found" | "error";
  radius: number;
  error?: string | null;
  modified: string;
}

interface SourceTNSAssociationProps {
  sourceId: string;
  name?: string | null;
  info?: any;
  tnsRequest?: TNSRequest | null;
  readOnly?: boolean;
}

const tnsUrl = (name: string) =>
  `https://www.wis-tns.org/object/${name.trim().split(/\s+/).pop()}`;

const SourceTNSAssociation = ({
  sourceId,
  name,
  info,
  tnsRequest,
  readOnly = false,
}: SourceTNSAssociationProps) => {
  const dispatch = useAppDispatch();
  const dark = useTheme().palette.mode === "dark";
  const [updateSource] = useUpdateSourceMutation();
  const [addTNS] = useAddTNSMutation();
  const [open, setOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [nameError, setNameError] = useState("");
  const [editMode, setEditMode] = useState(false);
  const [radius, setRadius] = useState("2");
  const [pending, setPending] = useState<"save" | "search" | "clear" | null>(
    null,
  );

  const trimmed = newName.trim().replace(/\s+/g, " ");
  const edited = trimmed !== (name ?? "");
  const searching =
    tnsRequest?.status === "pending" || tnsRequest?.status === "processing";
  const busy = pending !== null || searching;
  const failed = tnsRequest?.status === "error";
  const lastSearch = `Last search (${tnsRequest?.modified.slice(0, 10)})`;
  const searchResult = name
    ? null
    : tnsRequest?.status === "not_found"
      ? `${lastSearch}: no TNS object within ${tnsRequest.radius}″`
      : failed
        ? `${lastSearch} failed: ${tnsRequest.error?.replace(/\.$/, "") || "unknown error"}`
        : null;
  const group = info?.reporting_group?.group_name;
  const summary = [
    info?.object_type?.name,
    info?.discoverydate &&
      `discovered ${String(info.discoverydate).slice(0, 10)}${group ? ` by ${group}` : ""}`,
    info?.redshift != null && `z = ${info.redshift}`,
  ]
    .filter(Boolean)
    .join(" · ");

  const save = async () => {
    setPending("save");
    const response = await addTNS({
      id: sourceId,
      formData: { tns_name: trimmed },
    });
    setPending(null);
    if ("error" in response) {
      setNameError(
        (response.error as any)?.data?.message ?? "TNS check failed",
      );
      return;
    }
    const { tns_name, warning } = response.data;
    dispatch(
      warning
        ? showNotification(
            `${tns_name} saved without a TNS check (${warning})`,
            "warning",
          )
        : showNotification(`Linked to ${tns_name}`),
    );
    setOpen(false);
  };

  const search = async () => {
    setPending("search");
    const response = await addTNS({
      id: sourceId,
      formData: { radius: Number(radius) },
    });
    setPending(null);
    if ("error" in response) return;
    dispatch(showNotification("Searching TNS around source"));
    setOpen(false);
  };

  const clear = async () => {
    setPending("clear");
    const response = await updateSource({
      id: sourceId,
      payload: { tns_name: null, tns_info: null },
    });
    setPending(null);
    if ("error" in response) return;
    dispatch(showNotification("Source TNS name successfully cleared."));
    setOpen(false);
  };

  const nameField = (
    <Box sx={{ display: "flex", alignItems: "flex-start", gap: 1.5 }}>
      <TextField
        variant="standard"
        data-testid="updateTNSNameTextfield"
        placeholder="SN 2024ykl"
        error={!!nameError}
        helperText={nameError || "Checked on TNS before it is saved"}
        value={newName}
        onChange={(e) => {
          setNewName(e.target.value);
          setNameError("");
        }}
        autoFocus
        fullWidth
        slotProps={{
          input: { sx: { fontSize: "1.25rem", fontWeight: 600 } },
          htmlInput: { "aria-label": "TNS name" },
        }}
      />
      <Button
        primary
        size="small"
        sx={{ mt: 0.75, flexShrink: 0 }}
        onClick={save}
        disabled={busy || !trimmed || (!edited && !!info)}
        data-testid="updateTNSNameSubmitButton"
      >
        {pending === "save" ? "Checking TNS" : "Save"}
      </Button>
      {name && (
        <Button
          secondary
          size="small"
          sx={{ mt: 0.75, flexShrink: 0 }}
          onClick={clear}
          disabled={busy}
          data-testid="clearTNSNameButton"
        >
          Clear
        </Button>
      )}
    </Box>
  );

  const nameHeader = (
    <Box>
      <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
        <Link
          href={tnsUrl(name ?? "")}
          target="_blank"
          rel="noopener noreferrer"
          underline="none"
          data-testid="tnsLink"
          sx={nameLinkSx}
        >
          {name}
        </Link>
        {!readOnly && (
          <Tooltip title="Edit">
            <IconButton
              size="small"
              onClick={() => setEditMode(true)}
              data-testid="editTNSNameButton"
              sx={{
                color: "text.secondary",
                "&:hover": { color: "primary.main" },
              }}
            >
              <EditIcon sx={{ fontSize: "1rem" }} />
            </IconButton>
          </Tooltip>
        )}
      </Box>
      <Typography variant="body2" sx={{ color: "text.secondary" }}>
        {info ? summary : "Not checked on TNS"}
      </Typography>
    </Box>
  );

  return (
    <>
      <Tooltip title={searching ? "Searching TNS" : (searchResult ?? "")}>
        <Chip
          size="small"
          data-testid="tnsNameChip"
          variant={name ? "filled" : "outlined"}
          sx={
            name
              ? undefined
              : failed
                ? {
                    ...emptyChipSx,
                    color: "error.main",
                    borderColor: "error.main",
                  }
                : emptyChipSx
          }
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
          onClick={
            readOnly && !name
              ? undefined
              : () => {
                  setNewName(name ?? "");
                  setNameError("");
                  setEditMode(false);
                  setOpen(true);
                }
          }
        />
      </Tooltip>
      <EditDialog
        open={open}
        onClose={() => setOpen(false)}
        title="TNS"
        maxWidth={info ? "sm" : "xs"}
        closeLabel="Close"
        actions={
          !readOnly &&
          name && (
            <Button
              primary
              onClick={search}
              disabled={busy || !(Number(radius) > 0)}
              data-testid="tnsSearchButton"
            >
              Search TNS
            </Button>
          )
        }
      >
        {name ? (
          editMode && !readOnly ? (
            nameField
          ) : (
            nameHeader
          )
        ) : editMode ? (
          nameField
        ) : (
          <Box sx={{ display: "flex", alignItems: "flex-start", gap: 1.5 }}>
            <TextField
              variant="standard"
              type="number"
              data-testid="tnsSearchRadiusTextfield"
              helperText="Search radius around the source"
              value={radius}
              onChange={(e) => setRadius(e.target.value)}
              fullWidth
              slotProps={{
                input: {
                  sx: { fontSize: "1.25rem", fontWeight: 600 },
                  endAdornment: (
                    <InputAdornment position="end">arcsec</InputAdornment>
                  ),
                },
                htmlInput: { "aria-label": "Search radius (arcsec)" },
              }}
            />
            <Button
              primary
              size="small"
              sx={{ mt: 0.75, flexShrink: 0 }}
              onClick={search}
              disabled={busy || !(Number(radius) > 0)}
              data-testid="tnsSearchButton"
            >
              Search TNS
            </Button>
          </Box>
        )}
        {info && (
          <Box
            sx={{
              maxHeight: 280,
              overflow: "auto",
              p: 1,
              border: 1,
              borderColor: "divider",
              borderRadius: 1,
            }}
          >
            <ReactJson
              src={info}
              name={false}
              collapsed={1}
              sortKeys
              displayDataTypes={false}
              displayObjectSize={false}
              enableClipboard={false}
              theme={dark ? "monokai" : "rjv-default"}
              style={{ background: "none", fontSize: "12px", lineHeight: 1.5 }}
            />
          </Box>
        )}
        {!readOnly && name && (
          <TextField
            data-testid="tnsSearchRadiusTextfield"
            size="small"
            type="number"
            label="Search radius (arcsec)"
            value={radius}
            onChange={(e) => setRadius(e.target.value)}
            fullWidth
          />
        )}
        {!readOnly && searching && (
          <Typography variant="body2" sx={{ color: "text.secondary" }}>
            Searching TNS
          </Typography>
        )}
        {!readOnly &&
          searchResult &&
          (failed ? (
            <Alert severity="error" data-testid="tnsSearchResult">
              {searchResult}
            </Alert>
          ) : (
            <Typography
              variant="body2"
              data-testid="tnsSearchResult"
              sx={{ color: "text.secondary" }}
            >
              {searchResult}
            </Typography>
          ))}
        {!readOnly && !name && (
          <Link
            component="button"
            variant="body2"
            underline="none"
            onClick={() => setEditMode(!editMode)}
            data-testid="enterTNSNameButton"
            sx={{
              alignSelf: "flex-start",
              color: "text.secondary",
              "&:hover": { color: "primary.main" },
            }}
          >
            {editMode ? "Search TNS instead" : "Enter a TNS name instead"}
          </Link>
        )}
      </EditDialog>
    </>
  );
};

export default SourceTNSAssociation;
