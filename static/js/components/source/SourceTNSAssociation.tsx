import { Fragment, useState } from "react";
import CloseIcon from "@mui/icons-material/Close";
import EditIcon from "@mui/icons-material/Edit";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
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
import HoverAction from "./HoverAction";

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
  const [showPayload, setShowPayload] = useState(false);
  const [radius, setRadius] = useState("2");
  const [pending, setPending] = useState<"save" | "search" | "clear" | null>(
    null,
  );

  const trimmed = newName.trim().replace(/\s+/g, " ");
  const edited = trimmed !== (name ?? "");
  const editing = !readOnly && editMode;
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
  const discoveredBy = [
    info?.discovery_data_source?.group_name,
    info?.reporting_group?.group_name,
    info?.discoverer,
  ].find((who) => who && who !== "None");
  const details = [
    ["Type", info?.object_type?.name],
    ["Redshift", info?.redshift],
    [
      "Discovered",
      info?.discoverydate &&
        `${String(info.discoverydate).slice(0, 10)}${discoveredBy ? ` by ${discoveredBy}` : ""}`,
    ],
    [
      "Discovery mag",
      info?.discoverymag != null &&
        `${info.discoverymag}${info.discmagfilter?.name ? ` (${info.discmagfilter.name})` : ""}`,
    ],
    [
      "Host",
      info?.hostname &&
        `${info.hostname}${info.host_redshift != null ? ` (z = ${info.host_redshift})` : ""}`,
    ],
    ["Other names", info?.internal_names],
    ["Spectra on TNS", info?.spectra?.length || null],
  ].filter(([, value]) => value != null && value !== "" && value !== false);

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

  const openDialog = () => {
    setNewName(name ?? "");
    setNameError("");
    setEditMode(false);
    setShowPayload(false);
    setOpen(true);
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
          {...(name
            ? {
                component: "a",
                href: tnsUrl(name),
                target: "_blank",
                rel: "noopener noreferrer",
                clickable: true,
              }
            : { onClick: readOnly ? undefined : openDialog })}
        />
      </Tooltip>
      {name && (
        <HoverAction>
          <Tooltip title={readOnly ? "TNS details" : "TNS details and edit"}>
            <IconButton
              size="small"
              aria-label="TNS details"
              onClick={openDialog}
              data-testid="tnsDetailsButton"
            >
              {readOnly ? <InfoOutlinedIcon /> : <EditIcon />}
            </IconButton>
          </Tooltip>
        </HoverAction>
      )}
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
        {editing ? (
          <Box sx={{ display: "flex", alignItems: "flex-start", gap: 1.5 }}>
            <TextField
              variant="standard"
              data-testid="updateTNSNameTextfield"
              placeholder="SN 2024ykl"
              error={!!nameError}
              helperText={
                nameError ||
                (trimmed
                  ? "Checked on TNS before it is saved"
                  : "Save to remove the TNS name")
              }
              value={newName}
              onChange={(e) => {
                setNewName(e.target.value);
                setNameError("");
              }}
              autoFocus
              fullWidth
              slotProps={{
                input: {
                  sx: { fontSize: "1.25rem", fontWeight: 600 },
                  endAdornment: newName && (
                    <InputAdornment position="end">
                      <IconButton
                        size="small"
                        aria-label="Clear the name"
                        onClick={() => {
                          setNewName("");
                          setNameError("");
                        }}
                        data-testid="clearTNSNameButton"
                        sx={{ color: "text.secondary" }}
                      >
                        <CloseIcon sx={{ fontSize: "1rem" }} />
                      </IconButton>
                    </InputAdornment>
                  ),
                },
                htmlInput: { "aria-label": "TNS name" },
              }}
            />
            <Button
              primary
              size="small"
              sx={{ mt: 0.75, flexShrink: 0 }}
              onClick={trimmed ? save : clear}
              disabled={busy || (!trimmed && !name) || (!edited && !!info)}
              data-testid="updateTNSNameSubmitButton"
            >
              {pending === "save" ? "Checking TNS" : "Save"}
            </Button>
            <Button
              secondary
              size="small"
              sx={{ mt: 0.75, flexShrink: 0 }}
              onClick={() => {
                setEditMode(false);
                setNewName(name ?? "");
                setNameError("");
              }}
              disabled={busy}
              data-testid="cancelTNSEditButton"
            >
              Cancel
            </Button>
          </Box>
        ) : !name ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
            <TextField
              data-testid="tnsSearchRadiusTextfield"
              size="small"
              type="number"
              label="Radius (arcsec)"
              value={radius}
              onChange={(e) => setRadius(e.target.value)}
              sx={{ width: 130 }}
            />
            <Button
              primary
              onClick={search}
              disabled={busy || !(Number(radius) > 0)}
              data-testid="tnsSearchButton"
            >
              Search TNS
            </Button>
            <Link
              component="button"
              variant="body2"
              underline="none"
              onClick={() => setEditMode(true)}
              data-testid="enterTNSNameButton"
              sx={{
                ml: "auto",
                color: "text.secondary",
                "&:hover": { color: "primary.main" },
              }}
            >
              Enter name
            </Link>
          </Box>
        ) : (
          <Box>
            <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
              <Link
                href={tnsUrl(name ?? "")}
                target="_blank"
                rel="noopener noreferrer"
                underline="none"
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
            {info ? (
              <Box
                component="dl"
                data-testid="tnsDetails"
                sx={{
                  display: "grid",
                  gridTemplateColumns: "auto 1fr",
                  columnGap: 2,
                  rowGap: 0.5,
                  m: 0,
                  mt: 1,
                }}
              >
                {details.map(([label, value]) => (
                  <Fragment key={label}>
                    <Typography
                      component="dt"
                      variant="body2"
                      sx={{ color: "text.secondary" }}
                    >
                      {label}
                    </Typography>
                    <Typography component="dd" variant="body2" sx={{ m: 0 }}>
                      {value}
                    </Typography>
                  </Fragment>
                ))}
              </Box>
            ) : (
              <Typography variant="body2" sx={{ color: "text.secondary" }}>
                Not checked on TNS
              </Typography>
            )}
          </Box>
        )}
        {info && (
          <Link
            component="button"
            variant="body2"
            underline="none"
            onClick={() => setShowPayload(!showPayload)}
            data-testid="tnsPayloadToggle"
            sx={{
              alignSelf: "flex-start",
              color: "text.secondary",
              "&:hover": { color: "primary.main" },
            }}
          >
            {showPayload ? "Hide TNS payload" : "Show TNS payload"}
          </Link>
        )}
        {info && showPayload && (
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
        {!readOnly && (
          <>
            {name && (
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
            {searching && (
              <Typography variant="body2" sx={{ color: "text.secondary" }}>
                Searching TNS
              </Typography>
            )}
            {searchResult &&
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
          </>
        )}
      </EditDialog>
    </>
  );
};

export default SourceTNSAssociation;
