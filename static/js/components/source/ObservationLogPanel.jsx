import React, { useCallback, useEffect, useMemo, useState } from "react";
import PropTypes from "prop-types";

import AddIcon from "@mui/icons-material/Add";
import ArticleIcon from "@mui/icons-material/Article";
import CloseIcon from "@mui/icons-material/Close";
import DeleteIcon from "@mui/icons-material/Delete";
import DownloadIcon from "@mui/icons-material/Download";
import EditIcon from "@mui/icons-material/Edit";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import OpenInFullIcon from "@mui/icons-material/OpenInFull";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import FormControl from "@mui/material/FormControl";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import TableSortLabel from "@mui/material/TableSortLabel";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import Button from "../Button";

const STATUS_OPTIONS = ["Observed", "Not Observed", "Cancelled", "Planned"];
const LOG_STATUS_OPTIONS = ["Active", "Inactive"];
const DEFAULT_LOG_STATUS = "Inactive";

const DETAIL_FIELDS = [
  ["target", "Target"],
  ["usable", "Usable"],
  ["data", "Data"],
  ["red", "Red"],
  ["red2025", "Red 2025"],
  ["stf", "STF"],
  ["mod", "Mod"],
  ["nFrames", "N_frames"],
  ["tIntMinutes", "T_int(min)"],
  ["nUsed", "N_used"],
  ["strehl", "Strehl"],
  ["fwhm", "FWHM"],
  ["astError", "Ast_Err"],
  ["nRef", "N_ref"],
  ["sourceAstErrorX", "Ast_Err_X(pix)"],
  ["sourceAstErrorY", "Ast_Err_Y(pix)"],
  ["timeLostComments", "T_Lost_Notes"],
  ["timeLostNights", "T_Lost(nights)"],
  ["timeAllocatedNights", "T_Allocated(nights)"],
  ["reducePyRun", "reduce.py_run"],
  ["analysisPyRun", "analysis.py run"],
  ["otherNotes", "Other_notes"],
];

const emptyDetails = Object.fromEntries(
  DETAIL_FIELDS.map(([key]) => [key, ""]),
);

const emptyNightMetadata = {
  utDate: "",
  program: "",
  weather: "",
  observers: "",
  saOa: "",
  dataDirectory: "",
  comment1: "",
  nightLogUrl: "",
};

const emptyObservation = {
  observationDate: "",
  observingRun: "",
  instrument: "",
  observer: "",
  exposureMinutes: "",
  seeing: "",
  status: "Observed",
  notes: "",
  googleDocUrl: "",
  details: emptyDetails,
  nightMetadata: emptyNightMetadata,
};

const FULLSCREEN_COLUMNS = [
  ["observingRun", "Run Name"],
  ["observationDate", "Date (UT)"],
  ["instrument", "Instrument"],
  ["googleDocUrl", "Links"],
  ...DETAIL_FIELDS,
  ["observer", "Observer"],
  ["exposureMinutes", "Exposure"],
  ["seeing", "Seeing"],
  ["status", "Status"],
  ["notes", "Notes"],
];

async function requestJSON(url, options = {}) {
  const response = await fetch(url, {
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });
  const payload = await response.json();
  if (!response.ok || payload.status === "error") {
    throw new Error(payload.message || "Observation log request failed.");
  }
  return payload.data;
}

function sortedObservations(observations) {
  return [...observations].sort((a, b) =>
    String(b.observationDate || "").localeCompare(
      String(a.observationDate || ""),
    ),
  );
}

function isExternalUrl(value) {
  return /^https?:\/\//i.test(String(value || "").trim());
}

function csvEscape(value) {
  const stringValue =
    value === null || value === undefined ? "" : String(value);
  return `"${stringValue.replace(/"/g, '""')}"`;
}

function downloadCSV(sourceId, observations) {
  const headers = [
    "Observation Date",
    "Observing Run",
    "Instrument",
    "Observer",
    "Exposure Minutes",
    "Seeing",
    "Status",
    "Notes",
    "Links",
    ...DETAIL_FIELDS.map(([, label]) => label),
  ];
  const rows = sortedObservations(observations).map((row) => [
    row.observationDate,
    row.observingRun,
    row.instrument,
    row.observer,
    row.exposureMinutes,
    row.seeing,
    row.status,
    row.notes,
    row.googleDocUrl,
    ...DETAIL_FIELDS.map(([key]) => row.details?.[key]),
  ]);
  const csv = [headers, ...rows]
    .map((row) => row.map(csvEscape).join(","))
    .join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${sourceId}_observation_log.csv`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function formatExposure(value) {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue)) {
    return "-";
  }
  return `${Number.isInteger(numberValue) ? numberValue : numberValue.toFixed(1)}m`;
}

function formatSeeing(value) {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  const numberValue = Number(value);
  if (!Number.isFinite(numberValue)) {
    return String(value);
  }
  return numberValue.toFixed(1);
}

function summarizeObservations(observations) {
  const runs = new Set(
    observations
      .map((row) => row.observingRun || row.instrument)
      .filter((value) => value),
  );
  const totalExposure = observations.reduce((total, row) => {
    const exposure = Number(row.exposureMinutes);
    return Number.isFinite(exposure) ? total + exposure : total;
  }, 0);
  const lastObserved = sortedObservations(observations).find(
    (row) => row.observationDate,
  );
  const firstObserved = sortedObservations(observations)
    .reverse()
    .find((row) => row.observationDate);
  return {
    observationCount: observations.length,
    runCount: runs.size,
    totalExposure,
    firstObserved: firstObserved?.observationDate || "-",
    lastObserved: lastObserved?.observationDate || "-",
  };
}

function getChipSx(value, type, theme) {
  if (type === "status") {
    if (value === "Observed") {
      return { color: theme.palette.success.dark };
    }
    if (value === "Not Observed") {
      return { color: theme.palette.info.main };
    }
    if (value === "Cancelled") {
      return { color: theme.palette.error.main };
    }
    return { color: theme.palette.text.secondary };
  }

  const numberValue = Number(value);
  if (!Number.isFinite(numberValue)) {
    return {
      backgroundColor: theme.palette.action.disabledBackground,
      color: theme.palette.text.secondary,
      fontWeight: 700,
    };
  }
  const [backgroundColor, color] =
    numberValue < 1
      ? ["#a6df98", "#215321"]
      : numberValue <= 1.5
        ? ["#ffe16a", "#5f4b00"]
        : ["#d32f2f", "#ffffff"];
  return { backgroundColor, color, fontWeight: 700 };
}

function ObservationDialog({ open, observation, onClose, onSave }) {
  const [formData, setFormData] = useState(emptyObservation);

  useEffect(() => {
    setFormData({
      ...emptyObservation,
      ...(observation || {}),
      details: {
        ...emptyDetails,
        ...(observation?.details || {}),
        usable: observation?.details?.usable || observation?.details?.use || "",
      },
      nightMetadata: {
        ...emptyNightMetadata,
        ...(observation?.nightMetadata || {}),
      },
    });
  }, [observation, open]);

  const setField = (field, value) => {
    setFormData((current) => ({ ...current, [field]: value }));
  };

  const setDetailField = (field, value) => {
    setFormData((current) => ({
      ...current,
      details: {
        ...current.details,
        [field]: value,
      },
    }));
  };

  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
      <DialogTitle>
        {observation?.id ? "Edit Observation" : "Add Observation"}
      </DialogTitle>
      <DialogContent dividers>
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, sm: 4 }}>
            <TextField
              label="Observation Date"
              type="date"
              value={formData.observationDate}
              onChange={(event) =>
                setField("observationDate", event.target.value)
              }
              fullWidth
              InputLabelProps={{ shrink: true }}
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4 }}>
            <TextField
              label="Observing Run"
              value={formData.observingRun}
              onChange={(event) => setField("observingRun", event.target.value)}
              fullWidth
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4 }}>
            <TextField
              label="Instrument"
              value={formData.instrument}
              onChange={(event) => setField("instrument", event.target.value)}
              fullWidth
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4 }}>
            <TextField
              label="Observer"
              value={formData.observer}
              onChange={(event) => setField("observer", event.target.value)}
              fullWidth
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 4 }}>
            <TextField
              label="Exposure Time"
              type="number"
              value={formData.exposureMinutes}
              onChange={(event) =>
                setField("exposureMinutes", event.target.value)
              }
              fullWidth
              inputProps={{ min: 0, step: 0.1 }}
              helperText="minutes"
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 2 }}>
            <TextField
              label="Seeing"
              type="number"
              value={formData.seeing}
              onChange={(event) => setField("seeing", event.target.value)}
              fullWidth
              inputProps={{ min: 0, max: 3, step: 0.1 }}
              helperText="0.0-3.0"
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 2 }}>
            <FormControl fullWidth>
              <InputLabel id="observation-log-status-label">Status</InputLabel>
              <Select
                labelId="observation-log-status-label"
                label="Status"
                value={formData.status}
                onChange={(event) => setField("status", event.target.value)}
              >
                {STATUS_OPTIONS.map((option) => (
                  <MenuItem value={option} key={option}>
                    {option}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
          <Grid size={{ xs: 12 }}>
            <TextField
              label="Notes"
              value={formData.notes}
              onChange={(event) => setField("notes", event.target.value)}
              multiline
              minRows={2}
              fullWidth
            />
          </Grid>
          <Grid size={{ xs: 12, sm: 6 }}>
            <TextField
              label="Links"
              value={formData.googleDocUrl}
              onChange={(event) => setField("googleDocUrl", event.target.value)}
              fullWidth
              helperText="Use a full http:// or https:// URL"
            />
          </Grid>
          <Grid size={{ xs: 12 }}>
            <Divider>
              <Typography variant="caption">Observation Details</Typography>
            </Divider>
          </Grid>
          {DETAIL_FIELDS.map(([key, label]) => (
            <Grid
              size={{ xs: 12 }}
              sm={key === "otherNotes" ? 12 : 4}
              key={key}
            >
              <TextField
                label={label}
                value={formData.details[key]}
                onChange={(event) => setDetailField(key, event.target.value)}
                fullWidth
                multiline={["timeLostComments", "otherNotes"].includes(key)}
                minRows={
                  ["timeLostComments", "otherNotes"].includes(key) ? 2 : 1
                }
              />
            </Grid>
          ))}
        </Grid>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={() => onSave(formData)}>
          Save
        </Button>
      </DialogActions>
    </Dialog>
  );
}

ObservationDialog.propTypes = {
  open: PropTypes.bool.isRequired,
  observation: PropTypes.shape(Object),
  onClose: PropTypes.func.isRequired,
  onSave: PropTypes.func.isRequired,
};

ObservationDialog.defaultProps = {
  observation: null,
};

function TargetDocumentDialog({ open, targetDocumentUrl, onClose, onSave }) {
  const [url, setUrl] = useState("");

  useEffect(() => {
    setUrl(targetDocumentUrl || "");
  }, [targetDocumentUrl, open]);

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Target Document</DialogTitle>
      <DialogContent dividers>
        <TextField
          label="Target-specific document URL"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          fullWidth
          helperText="Use a full http:// or https:// URL. Leave blank to remove."
        />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={() => onSave(url)}>
          Save
        </Button>
      </DialogActions>
    </Dialog>
  );
}

TargetDocumentDialog.propTypes = {
  open: PropTypes.bool.isRequired,
  targetDocumentUrl: PropTypes.string,
  onClose: PropTypes.func.isRequired,
  onSave: PropTypes.func.isRequired,
};

TargetDocumentDialog.defaultProps = {
  targetDocumentUrl: "",
};

function ObservationLogFullScreenDialog({
  open,
  sourceId,
  rows,
  onClose,
  onExport,
}) {
  const [orderBy, setOrderBy] = useState("observationDate");
  const [order, setOrder] = useState("desc");

  const renderCell = (row, key) => {
    if (key === "googleDocUrl") {
      const link = isExternalUrl(row.googleDocUrl) ? row.googleDocUrl : "";
      return (
        <Tooltip title={link ? "Open external link" : "No external link"}>
          <span>
            <IconButton
              size="small"
              href={link || undefined}
              target="_blank"
              rel="noopener noreferrer"
              disabled={!link}
            >
              <ArticleIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
      );
    }
    if (key === "exposureMinutes") {
      return formatExposure(row.exposureMinutes);
    }
    if (key === "seeing") {
      return formatSeeing(row.seeing);
    }
    if (Object.prototype.hasOwnProperty.call(emptyDetails, key)) {
      return row.details?.[key] || "";
    }
    return row[key] || "";
  };

  const sortableValue = (row, key) => {
    if (Object.prototype.hasOwnProperty.call(emptyDetails, key)) {
      return row.details?.[key];
    }
    return row[key];
  };

  const sortedRows = useMemo(() => {
    const compare = (left, right) => {
      const leftValue = sortableValue(left, orderBy);
      const rightValue = sortableValue(right, orderBy);
      const leftEmpty =
        leftValue === null || leftValue === undefined || leftValue === "";
      const rightEmpty =
        rightValue === null || rightValue === undefined || rightValue === "";
      if (leftEmpty || rightEmpty) {
        if (leftEmpty && rightEmpty) return 0;
        return leftEmpty ? 1 : -1;
      }
      const leftNumber = Number(leftValue);
      const rightNumber = Number(rightValue);
      const result =
        Number.isFinite(leftNumber) && Number.isFinite(rightNumber)
          ? leftNumber - rightNumber
          : String(leftValue).localeCompare(String(rightValue), undefined, {
              numeric: true,
              sensitivity: "base",
            });
      return order === "asc" ? result : -result;
    };
    return [...rows].sort(compare);
  }, [order, orderBy, rows]);

  const requestSort = (key) => {
    if (orderBy === key) {
      setOrder((current) => (current === "asc" ? "desc" : "asc"));
    } else {
      setOrderBy(key);
      setOrder("asc");
    }
  };

  return (
    <Dialog open={open} onClose={onClose} fullScreen>
      <DialogTitle>
        <Typography variant="h6">Observation Log</Typography>
        <IconButton
          aria-label="close"
          onClick={onClose}
          sx={{
            position: "absolute",
            right: 8,
            top: 8,
            color: (theme) => theme.palette.grey[500],
          }}
        >
          <CloseIcon />
        </IconButton>
      </DialogTitle>
      <DialogContent dividers sx={{ p: 0 }}>
        <Box
          sx={{
            display: "flex",
            justifyContent: "flex-end",
            gap: 1,
            px: 1,
            py: 1,
          }}
        >
          <Button
            variant="outlined"
            size="small"
            endIcon={<DownloadIcon />}
            disabled={rows.length === 0}
            onClick={() => onExport(sourceId, rows)}
          >
            Export
          </Button>
        </Box>
        <Box sx={{ overflow: "auto", height: "calc(100vh - 112px)" }}>
          <Table
            size="small"
            stickyHeader
            sx={{
              minWidth: 2600,
              "& th": {
                whiteSpace: "nowrap",
                fontWeight: 700,
              },
              "& td": {
                maxWidth: 220,
                verticalAlign: "top",
              },
            }}
          >
            <TableHead>
              <TableRow>
                {FULLSCREEN_COLUMNS.map(([key, label]) => (
                  <TableCell
                    key={label}
                    sortDirection={orderBy === key ? order : false}
                  >
                    <TableSortLabel
                      active={orderBy === key}
                      direction={orderBy === key ? order : "asc"}
                      onClick={() => requestSort(key)}
                    >
                      {label}
                    </TableSortLabel>
                  </TableCell>
                ))}
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.length === 0 && (
                <TableRow>
                  <TableCell colSpan={FULLSCREEN_COLUMNS.length}>
                    <Typography color="text.secondary">
                      No observations recorded.
                    </Typography>
                  </TableCell>
                </TableRow>
              )}
              {sortedRows.map((row) => (
                <TableRow key={row.id} hover>
                  {FULLSCREEN_COLUMNS.map(([key, label]) => {
                    const value = renderCell(row, key);
                    return (
                      <TableCell key={`${row.id}-${label}`}>
                        {key === "googleDocUrl" ? (
                          value
                        ) : (
                          <Typography
                            variant="body2"
                            sx={{
                              whiteSpace: [
                                "notes",
                                "otherNotes",
                                "timeLostComments",
                              ].includes(key)
                                ? "normal"
                                : "nowrap",
                            }}
                          >
                            {value}
                          </Typography>
                        )}
                      </TableCell>
                    );
                  })}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Box>
      </DialogContent>
    </Dialog>
  );
}

ObservationLogFullScreenDialog.propTypes = {
  open: PropTypes.bool.isRequired,
  sourceId: PropTypes.oneOfType([PropTypes.number, PropTypes.string])
    .isRequired,
  rows: PropTypes.arrayOf(PropTypes.shape({})).isRequired,
  onClose: PropTypes.func.isRequired,
  onExport: PropTypes.func.isRequired,
};

export default function ObservationLogPanel({ sourceId, sourceGroups = [] }) {
  const theme = useTheme();
  const [canEdit, setCanEdit] = useState(false);
  const [observations, setObservations] = useState([]);
  const [targetDocumentUrl, setTargetDocumentUrl] = useState("");
  const [logStatus, setLogStatus] = useState(DEFAULT_LOG_STATUS);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [fullScreenOpen, setFullScreenOpen] = useState(false);
  const [targetDialogOpen, setTargetDialogOpen] = useState(false);
  const [editingObservation, setEditingObservation] = useState(null);

  const endpoint = `/api/sources/${encodeURIComponent(sourceId)}/observation_log`;

  const refresh = useCallback(async () => {
    setLoading(true);
    setCanEdit(false);
    setError(null);
    try {
      const data = await requestJSON(endpoint);
      setCanEdit(data.canEdit === true);
      setObservations(data.observations || []);
      setTargetDocumentUrl(data.targetDocumentUrl || "");
      setLogStatus(data.logStatus || DEFAULT_LOG_STATUS);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }, [endpoint]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const summary = useMemo(
    () => summarizeObservations(observations),
    [observations],
  );
  const rows = useMemo(() => sortedObservations(observations), [observations]);

  const saveObservation = async (observation) => {
    setError(null);
    try {
      const isEditing = Boolean(editingObservation?.id);
      const data = await requestJSON(
        isEditing ? `${endpoint}/${editingObservation.id}` : endpoint,
        {
          method: isEditing ? "PUT" : "POST",
          body: JSON.stringify(observation),
        },
      );
      setObservations(data.observations || []);
      setTargetDocumentUrl(data.targetDocumentUrl || "");
      setLogStatus(data.logStatus || DEFAULT_LOG_STATUS);
      setDialogOpen(false);
      setEditingObservation(null);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const deleteObservation = async (observation) => {
    if (!window.confirm("Delete this observation?")) {
      return;
    }
    setError(null);
    try {
      const data = await requestJSON(`${endpoint}/${observation.id}`, {
        method: "DELETE",
      });
      setObservations(data.observations || []);
      setTargetDocumentUrl(data.targetDocumentUrl || "");
      setLogStatus(data.logStatus || DEFAULT_LOG_STATUS);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const saveTargetDocumentUrl = async (url) => {
    setError(null);
    try {
      const data = await requestJSON(endpoint, {
        method: "PATCH",
        body: JSON.stringify({ targetDocumentUrl: url }),
      });
      setObservations(data.observations || []);
      setTargetDocumentUrl(data.targetDocumentUrl || "");
      setLogStatus(data.logStatus || DEFAULT_LOG_STATUS);
      setTargetDialogOpen(false);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const saveLogStatus = async (nextStatus) => {
    setError(null);
    try {
      const data = await requestJSON(endpoint, {
        method: "PATCH",
        body: JSON.stringify({ logStatus: nextStatus }),
      });
      setObservations(data.observations || []);
      setTargetDocumentUrl(data.targetDocumentUrl || "");
      setLogStatus(data.logStatus || DEFAULT_LOG_STATUS);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  return (
    <Accordion defaultExpanded disableGutters>
      <AccordionSummary
        component="div"
        expandIcon={<ExpandMoreIcon />}
        aria-controls="observation-log-content"
        id="observation-log-header"
      >
        <Box
          sx={{
            width: "100%",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1,
            mr: 1,
          }}
        >
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
            <Typography variant="h6" sx={{ fontWeight: 400 }}>
              Observation Log
            </Typography>
            <Tooltip title="Records what actually happened during observing runs for this source.">
              <InfoOutlinedIcon color="action" fontSize="small" />
            </Tooltip>
          </Box>
          <Box sx={{ display: "flex", gap: 1 }}>
            <Button
              variant="contained"
              size="small"
              endIcon={<AddIcon />}
              disabled={!canEdit}
              onClick={(event) => {
                event.stopPropagation();
                setEditingObservation(null);
                setDialogOpen(true);
              }}
            >
              Add Observation
            </Button>
            <Button
              variant="outlined"
              size="small"
              endIcon={<DownloadIcon />}
              disabled={observations.length === 0}
              onClick={(event) => {
                event.stopPropagation();
                downloadCSV(sourceId, observations);
              }}
            >
              Export
            </Button>
            <Tooltip title="Open full observation log">
              <span>
                <IconButton
                  size="small"
                  disabled={observations.length === 0}
                  onClick={(event) => {
                    event.stopPropagation();
                    setFullScreenOpen(true);
                  }}
                >
                  <OpenInFullIcon fontSize="small" />
                </IconButton>
              </span>
            </Tooltip>
          </Box>
        </Box>
      </AccordionSummary>
      <AccordionDetails>
        {error && (
          <Alert severity="error" sx={{ mb: 1 }}>
            {error}
          </Alert>
        )}
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: {
              xs: "1fr",
              sm: "repeat(3, minmax(0, 1fr))",
              lg: "repeat(6, minmax(0, 1fr))",
            },
            gap: 1,
            mb: 1.5,
            alignItems: "center",
          }}
        >
          <Typography variant="body2">
            <b>{summary.observationCount}</b>{" "}
            {summary.observationCount === 1 ? "observation" : "observations"}{" "}
            across <b>{summary.runCount}</b>{" "}
            {summary.runCount === 1 ? "run/instrument" : "runs/instruments"}
          </Typography>
          <Typography variant="body2">
            Total exposure: <b>{formatExposure(summary.totalExposure)}</b>
          </Typography>
          <Typography variant="body2">
            First Observation: <b>{summary.firstObserved}</b>
          </Typography>
          <Typography variant="body2">
            Last Observation: <b>{summary.lastObserved}</b>
          </Typography>
          <FormControl size="small" sx={{ minWidth: 130 }}>
            <InputLabel id="observation-log-target-status-label">
              Status
            </InputLabel>
            <Select
              labelId="observation-log-target-status-label"
              label="Status"
              value={logStatus}
              disabled={!canEdit}
              onChange={(event) => saveLogStatus(event.target.value)}
            >
              {LOG_STATUS_OPTIONS.map((option) => (
                <MenuItem value={option} key={option}>
                  {option}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
            <Tooltip
              title={
                targetDocumentUrl
                  ? "Open target-specific document"
                  : "No target-specific document set"
              }
            >
              <span>
                <Button
                  variant="outlined"
                  size="small"
                  endIcon={<ArticleIcon />}
                  href={targetDocumentUrl || undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                  disabled={!targetDocumentUrl}
                >
                  Cookbook
                </Button>
              </span>
            </Tooltip>
            <Tooltip title="Set target-specific document">
              <IconButton
                size="small"
                disabled={!canEdit}
                onClick={() => setTargetDialogOpen(true)}
              >
                <EditIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          </Box>
          {sourceGroups.length > 0 && (
            <Box
              sx={{
                gridColumn: "1 / -1",
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 0.5,
              }}
            >
              {sourceGroups.map((group) => (
                <Button
                  key={group.id}
                  variant="outlined"
                  size="small"
                  href={`/group_sources/${group.id}`}
                >
                  {`Sources: ${group.nickname || group.name || `Group ${group.id}`}`}
                </Button>
              ))}
            </Box>
          )}
        </Box>
        <Box sx={{ overflowX: "auto" }}>
          <Table size="small" sx={{ minWidth: 760 }}>
            <TableHead>
              <TableRow>
                <TableCell>Date (UT)</TableCell>
                <TableCell>Run / Instrument</TableCell>
                <TableCell>Observer</TableCell>
                <TableCell>Exposure</TableCell>
                <TableCell>Seeing</TableCell>
                <TableCell>Status</TableCell>
                <TableCell>Observing Log / Notes</TableCell>
                <TableCell align="right">Actions</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.length === 0 && (
                <TableRow>
                  <TableCell colSpan={8}>
                    <Typography color="text.secondary">
                      {loading
                        ? "Loading observation log..."
                        : "No observations recorded."}
                    </Typography>
                  </TableCell>
                </TableRow>
              )}
              {rows.map((row) => {
                const googleDocUrl = isExternalUrl(row.googleDocUrl)
                  ? row.googleDocUrl
                  : "";
                return (
                  <TableRow key={row.id} hover>
                    <TableCell>{row.observationDate || "-"}</TableCell>
                    <TableCell>
                      {[row.observingRun, row.instrument]
                        .filter(Boolean)
                        .join(" / ") || "-"}
                    </TableCell>
                    <TableCell>{row.observer || "-"}</TableCell>
                    <TableCell>{formatExposure(row.exposureMinutes)}</TableCell>
                    <TableCell>
                      <Chip
                        size="small"
                        label={formatSeeing(row.seeing)}
                        sx={getChipSx(row.seeing, "seeing", theme)}
                      />
                    </TableCell>
                    <TableCell>
                      <Typography
                        variant="body2"
                        sx={getChipSx(
                          row.status || "Observed",
                          "status",
                          theme,
                        )}
                      >
                        {row.status || "Observed"}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Box
                        sx={{ display: "flex", alignItems: "center", gap: 0.5 }}
                      >
                        <Tooltip
                          title={
                            googleDocUrl
                              ? "Open external link"
                              : "No external link"
                          }
                        >
                          <span>
                            <IconButton
                              size="small"
                              href={googleDocUrl || undefined}
                              target="_blank"
                              rel="noopener noreferrer"
                              disabled={!googleDocUrl}
                            >
                              <ArticleIcon fontSize="small" />
                            </IconButton>
                          </span>
                        </Tooltip>
                        <Typography
                          variant="body2"
                          sx={{
                            maxWidth: "20ch",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                          title={row.notes || ""}
                        >
                          {row.notes || "-"}
                        </Typography>
                      </Box>
                    </TableCell>
                    <TableCell align="right">
                      <Tooltip title="Edit">
                        <IconButton
                          size="small"
                          disabled={!canEdit}
                          onClick={() => {
                            setEditingObservation(row);
                            setDialogOpen(true);
                          }}
                        >
                          <EditIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                      <Tooltip title="Delete">
                        <IconButton
                          size="small"
                          disabled={!canEdit}
                          onClick={() => deleteObservation(row)}
                        >
                          <DeleteIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </Box>
      </AccordionDetails>
      <ObservationDialog
        open={dialogOpen}
        observation={editingObservation}
        onClose={() => {
          setDialogOpen(false);
          setEditingObservation(null);
        }}
        onSave={saveObservation}
      />
      <TargetDocumentDialog
        open={targetDialogOpen}
        targetDocumentUrl={targetDocumentUrl}
        onClose={() => setTargetDialogOpen(false)}
        onSave={saveTargetDocumentUrl}
      />
      <ObservationLogFullScreenDialog
        open={fullScreenOpen}
        sourceId={sourceId}
        rows={rows}
        onClose={() => setFullScreenOpen(false)}
        onExport={downloadCSV}
      />
    </Accordion>
  );
}

ObservationLogPanel.propTypes = {
  sourceId: PropTypes.oneOfType([PropTypes.number, PropTypes.string])
    .isRequired,
  sourceGroups: PropTypes.arrayOf(
    PropTypes.shape({
      id: PropTypes.oneOfType([PropTypes.number, PropTypes.string]).isRequired,
      name: PropTypes.string,
      nickname: PropTypes.string,
    }),
  ),
};
