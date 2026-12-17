import React, {
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import PropTypes from "prop-types";
import { useDispatch } from "react-redux";
import { useLocation, useSearchParams } from "react-router-dom";
import { showNotification } from "baselayer/components/Notifications";
import AddIcon from "@mui/icons-material/Add";
import DeleteIcon from "@mui/icons-material/Delete";
import DownloadIcon from "@mui/icons-material/Download";
import RefreshIcon from "@mui/icons-material/Refresh";
import SaveIcon from "@mui/icons-material/Save";
import HelpOutlineIcon from "@mui/icons-material/HelpOutlineOutlined";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Checkbox from "@mui/material/Checkbox";
import CircularProgress from "@mui/material/CircularProgress";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import SourceExplorerTable from "./SourceExplorerTable";
import Button from "../../Button";
import {
  builtinPresets,
  LONG_TE_PRESET,
  mjdNow,
  recentLongTeFilters,
} from "./sourceExplorerView";
import { useActiveTeam } from "../../../ducks/teams";

const PRESETS_STORAGE_KEY = "sourceExplorer.presets";
const BLANK_OPTION = "__blank__";
const SourceExplorerPlot = React.lazy(() => import("./SourceExplorerPlot"));
const DEFAULT_PLOT = { x: "l", y: "b" };

const DEFAULT_FILTER_OPERATORS = [
  ">",
  "<",
  "=",
  ">=",
  "<=",
  "between",
  "contains",
];
const EMPTY_COLUMNS = [];

const createFilter = () => ({
  id: `${Date.now()}_${Math.random()}`,
  column: "",
  op: "=",
  value: "",
  value2: "",
});

const initialTableState = {
  columns: [],
  data: [],
  totalRows: 0,
  pageNumber: 1,
  numPerPage: 25,
  sortBy: "obj_id",
  sortOrder: "asc",
};

async function requestJSON(url, options = {}) {
  const response = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json();
  if (payload.status !== "success") {
    throw new Error(payload.message || "Request failed");
  }
  return payload.data;
}

function loadPresets() {
  try {
    const raw = window.localStorage.getItem(PRESETS_STORAGE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch (error) {
    return {};
  }
}

function savePresets(presets) {
  window.localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(presets));
}

function filtersFromQuery(searchParams, defaultFilters) {
  const raw = searchParams.get("filters");
  if (raw === null) {
    return defaultFilters.map((filterItem) => ({
      ...createFilter(),
      ...filterItem,
    }));
  }
  try {
    return JSON.parse(raw).map((filterItem) => ({
      ...createFilter(),
      ...filterItem,
    }));
  } catch (error) {
    return [];
  }
}

function getAvailableColumns(columns, preferredColumns) {
  return preferredColumns.filter((column) => columns.includes(column));
}

function ensureColumnsSelected(currentColumns, columnsToAdd) {
  return Array.from(
    new Set(["obj_id", ...currentColumns, ...columnsToAdd.filter(Boolean)]),
  );
}

/**
 * @param {{
 *   view?: "table" | "plot",
 *   onViewChange?: (view: "table" | "plot") => void,
 * }} props
 */
export default function SourceAnnotationPanel({
  view = "table",
  onViewChange = () => {},
}) {
  const isPlot = view === "plot";
  const dispatch = useDispatch();
  const { activeTeam } = useActiveTeam();
  const groupIDs = (activeTeam?.groups ?? [])
    .map((group) => group.id)
    .join(",");
  const location = useLocation();
  const [, setSearchParams] = useSearchParams();
  const [initialSearch] = useState(location.search);
  const tableStateRef = useRef(initialTableState);
  const initializedRef = useRef(false);
  const tableRequestRef = useRef(0);
  const plotRequestRef = useRef(0);

  const [metadata, setMetadata] = useState(null);
  const [selectedColumns, setSelectedColumns] = useState([]);
  const [xColumn, setXColumn] = useState(null);
  const [yColumn, setYColumn] = useState(null);
  const [colorColumn, setColorColumn] = useState(null);
  const [xErrorColumn, setXErrorColumn] = useState(null);
  const [yErrorColumn, setYErrorColumn] = useState(null);
  const [logX, setLogX] = useState(false);
  const [logY, setLogY] = useState(false);
  const [filters, setFilters] = useState([]);
  const [debouncedFilters, setDebouncedFilters] = useState(null);
  const [appliedPlotFilters, setAppliedPlotFilters] = useState([]);
  const [appliedPlotConfig, setAppliedPlotConfig] = useState({
    xColumn: null,
    yColumn: null,
    colorColumn: null,
    xErrorColumn: null,
    yErrorColumn: null,
    logX: false,
    logY: false,
  });
  const [plotAxisState, setPlotAxisState] = useState({
    xRange: null,
    yRange: null,
  });
  const [presetName, setPresetName] = useState("");
  const [presetInput, setPresetInput] = useState("");
  const [presets, setPresets] = useState(loadPresets);
  const [tableState, setTableState] = useState(initialTableState);
  const [plotState, setPlotState] = useState({ columns: [], data: [] });
  const [loadingMetadata, setLoadingMetadata] = useState(true);
  const [loadingTable, setLoadingTable] = useState(false);
  const [loadingPlot, setLoadingPlot] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [plotRefresh, setPlotRefresh] = useState(0);

  const metadataByName = useMemo(
    () =>
      Object.fromEntries(
        (metadata?.columnMetadata || []).map((column) => [column.name, column]),
      ),
    [metadata],
  );

  const filterOperators = metadata?.filterOperators ?? DEFAULT_FILTER_OPERATORS;
  const numericColumns = metadata?.numericColumns ?? EMPTY_COLUMNS;
  const errorColumns = useMemo(
    () => numericColumns.filter((column) => /(^|[._])[^.]+_err$/.test(column)),
    [numericColumns],
  );
  const colorOptions = useMemo(
    () => [BLANK_OPTION, ...(metadata?.columns || [])],
    [metadata],
  );
  const errorOptions = useMemo(
    () => [BLANK_OPTION, ...errorColumns],
    [errorColumns],
  );

  const getDropdownOptionLabel = useCallback(
    (option) => (option === BLANK_OPTION ? " " : option || ""),
    [],
  );
  const handlePlotAxisStateChange = useCallback(
    (nextAxisState) =>
      setPlotAxisState((current) => ({ ...current, ...nextAxisState })),
    [],
  );

  useEffect(() => {
    setSelectedColumns((current) => {
      const next = ensureColumnsSelected(current, [
        xColumn,
        yColumn,
        xErrorColumn,
        yErrorColumn,
      ]);
      return next.length === current.length &&
        next.every((column, index) => column === current[index])
        ? current
        : next;
    });
  }, [xColumn, yColumn, xErrorColumn, yErrorColumn]);

  const getOperatorsForColumn = useCallback(
    (column) => {
      const columnType = metadataByName[column]?.type;
      if (columnType === "number") {
        return filterOperators;
      }
      return filterOperators.filter((operator) =>
        ["=", "contains"].includes(operator),
      );
    },
    [filterOperators, metadataByName],
  );

  const normalizedFilters = useMemo(
    () =>
      filters.filter(
        (filterItem) =>
          filterItem.column &&
          filterItem.op &&
          filterItem.value !== "" &&
          (filterItem.op !== "between" || filterItem.value2 !== ""),
      ),
    [filters],
  );
  const normalizedFiltersKey = JSON.stringify(normalizedFilters);

  // Opening the plot applies the current filters and plot settings.
  const [shownView, setShownView] = useState(view);
  if (shownView !== view) {
    setShownView(view);
    if (view === "plot") {
      setAppliedPlotConfig({
        xColumn,
        yColumn,
        colorColumn,
        xErrorColumn,
        yErrorColumn,
        logX,
        logY,
      });
      setAppliedPlotFilters(normalizedFilters);
      setPlotRefresh((current) => current + 1);
    }
  }

  useEffect(() => {
    tableRequestRef.current += 1;
    const timeout = window.setTimeout(
      () => setDebouncedFilters(JSON.parse(normalizedFiltersKey)),
      300,
    );
    return () => window.clearTimeout(timeout);
  }, [normalizedFiltersKey]);

  const fetchMetadata = useCallback(
    async (refresh = false) => {
      const endpoint = refresh
        ? "/api/source_table/refresh"
        : "/api/source_table/columns";
      const method = refresh ? "POST" : "GET";
      const data = await requestJSON(`${endpoint}?groupIDs=${groupIDs}`, {
        method,
      });
      setMetadata(data);
      return data;
    },
    [groupIDs],
  );

  const fetchTable = useCallback(
    async (nextState = {}) => {
      if (debouncedFilters === null) return;
      const requestId = ++tableRequestRef.current;
      setLoadingTable(true);
      try {
        const state = {
          ...tableStateRef.current,
          ...nextState,
        };
        const query = new URLSearchParams({
          columns: state.columns.join(","),
          pageNumber: String(state.pageNumber),
          numPerPage: String(state.numPerPage),
          sortBy: state.sortBy || "",
          sortOrder: state.sortOrder,
          filters: JSON.stringify(debouncedFilters),
          groupIDs,
        });
        const data = await requestJSON(`/api/source_table?${query.toString()}`);
        if (requestId !== tableRequestRef.current) return;
        setTableState((current) => ({
          ...current,
          ...state,
          ...data,
        }));
      } catch (error) {
        if (requestId === tableRequestRef.current) {
          dispatch(showNotification(error.message, "error"));
        }
      } finally {
        if (requestId === tableRequestRef.current) setLoadingTable(false);
      }
    },
    [dispatch, debouncedFilters, groupIDs],
  );

  const fetchPlot = useCallback(
    async (plotConfig, plotFilters) => {
      const plotX = plotConfig?.xColumn;
      const plotY = plotConfig?.yColumn;
      const plotColor = plotConfig?.colorColumn;
      const plotXError = plotConfig?.xErrorColumn;
      const plotYError = plotConfig?.yErrorColumn;
      if (!plotX || !plotY) {
        return;
      }
      const requestId = ++plotRequestRef.current;
      setLoadingPlot(true);
      try {
        const plotColumns = ["obj_id", plotX, plotY];
        if (plotColor) {
          plotColumns.push(plotColor);
        }
        if (plotXError) {
          plotColumns.push(plotXError);
        }
        if (plotYError) {
          plotColumns.push(plotYError);
        }
        const query = new URLSearchParams({
          columns: Array.from(new Set(plotColumns)).join(","),
          includeAll: "true",
          sampleSize: "10000",
          filters: JSON.stringify(plotFilters),
          groupIDs,
        });
        const data = await requestJSON(`/api/source_table?${query.toString()}`);
        if (requestId === plotRequestRef.current) setPlotState(data);
      } catch (error) {
        if (requestId === plotRequestRef.current) {
          dispatch(showNotification(error.message, "error"));
        }
      } finally {
        if (requestId === plotRequestRef.current) setLoadingPlot(false);
      }
    },
    [dispatch, groupIDs],
  );

  useEffect(() => {
    tableStateRef.current = tableState;
  }, [tableState]);

  useEffect(() => {
    const load = async () => {
      setLoadingMetadata(true);
      try {
        await fetchMetadata(false);
      } catch (error) {
        dispatch(showNotification(error.message, "error"));
      } finally {
        setLoadingMetadata(false);
      }
    };
    load();
  }, [dispatch, fetchMetadata]);

  useEffect(() => {
    if (!metadata || initializedRef.current) {
      return;
    }
    const searchParams = new URLSearchParams(initialSearch);
    const queryPresetName = searchParams.get("preset") || "";
    const queryColumns = searchParams.get("columns");
    const presetColumns = queryPresetName ? presets[queryPresetName] : null;
    const nextColumns =
      (queryColumns ? queryColumns.split(",").filter(Boolean) : null) ||
      presetColumns ||
      metadata.defaultTableColumns;
    const nextX =
      searchParams.get("x") || metadata.defaultPlot?.x || DEFAULT_PLOT.x;
    const nextY =
      searchParams.get("y") || metadata.defaultPlot?.y || DEFAULT_PLOT.y;
    const nextColor = searchParams.get("color") || null;
    const nextXError = searchParams.get("xError") || null;
    const nextYError = searchParams.get("yError") || null;
    const nextLogX = searchParams.get("logX") === "true";
    const nextLogY = searchParams.get("logY") === "true";
    const nextFilters = filtersFromQuery(
      searchParams,
      metadata.defaultFilters ?? [],
    );

    setPresetName(queryPresetName);
    setPresetInput(queryPresetName);
    setSelectedColumns(Array.from(new Set(["obj_id", ...nextColumns])));
    setXColumn(nextX);
    setYColumn(nextY);
    setColorColumn(nextColor);
    setXErrorColumn(nextXError);
    setYErrorColumn(nextYError);
    setLogX(nextLogX);
    setLogY(nextLogY);
    setFilters(nextFilters);
    setAppliedPlotFilters(nextFilters);
    setAppliedPlotConfig({
      xColumn: nextX,
      yColumn: nextY,
      colorColumn: nextColor,
      xErrorColumn: nextXError,
      yErrorColumn: nextYError,
      logX: nextLogX,
      logY: nextLogY,
    });
    initializedRef.current = true;
  }, [initialSearch, metadata, presets]);

  useEffect(() => {
    if (
      isPlot ||
      !metadata ||
      !initializedRef.current ||
      selectedColumns.length === 0 ||
      debouncedFilters === null
    ) {
      return;
    }
    fetchTable({
      columns: selectedColumns,
      pageNumber: 1,
    });
  }, [debouncedFilters, fetchTable, isPlot, metadata, selectedColumns]);

  useEffect(() => {
    if (
      !metadata ||
      !initializedRef.current ||
      !isPlot ||
      !appliedPlotConfig.xColumn ||
      !appliedPlotConfig.yColumn
    ) {
      return;
    }
    fetchPlot(appliedPlotConfig, appliedPlotFilters);
  }, [
    appliedPlotConfig,
    appliedPlotFilters,
    fetchPlot,
    metadata,
    isPlot,
    plotRefresh,
  ]);

  const annotationSearch = useMemo(() => {
    const searchParams = new URLSearchParams();
    searchParams.set("columns", selectedColumns.join(","));
    if (xColumn) {
      searchParams.set("x", xColumn);
    }
    if (yColumn) {
      searchParams.set("y", yColumn);
    }
    if (colorColumn) {
      searchParams.set("color", colorColumn);
    }
    if (xErrorColumn) {
      searchParams.set("xError", xErrorColumn);
    }
    if (yErrorColumn) {
      searchParams.set("yError", yErrorColumn);
    }
    if (presetName) {
      searchParams.set("preset", presetName);
    }
    searchParams.set("filters", JSON.stringify(normalizedFilters));
    if (logX) {
      searchParams.set("logX", "true");
    }
    if (logY) {
      searchParams.set("logY", "true");
    }
    return searchParams.toString();
  }, [
    colorColumn,
    logX,
    logY,
    normalizedFilters,
    presetName,
    selectedColumns,
    xColumn,
    xErrorColumn,
    yColumn,
    yErrorColumn,
  ]);

  useEffect(() => {
    if (!metadata || selectedColumns.length === 0) return;
    const next = new URLSearchParams(annotationSearch);
    next.set("view", view);
    const priorityMetricId = new URLSearchParams(location.search).get(
      "priorityMetricId",
    );
    if (priorityMetricId) next.set("priorityMetricId", priorityMetricId);
    if (next.toString() !== location.search.slice(1)) {
      setSearchParams(next, { replace: true, preventScrollReset: true });
    }
  }, [
    annotationSearch,
    location.search,
    metadata,
    selectedColumns.length,
    setSearchParams,
    view,
  ]);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await fetchMetadata(true);
      dispatch(showNotification("Source annotations refreshed"));
    } catch (error) {
      dispatch(showNotification(error.message, "error"));
    } finally {
      setRefreshing(false);
    }
  };

  const handleResetDefaultParameters = () => {
    if (!metadata) {
      return;
    }
    const nextColumns = ensureColumnsSelected(
      [],
      getAvailableColumns(metadata.columns, metadata.defaultTableColumns),
    );
    const nextPlotConfig = {
      xColumn: metadata.defaultPlot?.x || DEFAULT_PLOT.x,
      yColumn: metadata.defaultPlot?.y || DEFAULT_PLOT.y,
      colorColumn: null,
      xErrorColumn: null,
      yErrorColumn: null,
      logX: false,
      logY: false,
    };

    setSelectedColumns(nextColumns);
    setXColumn(nextPlotConfig.xColumn);
    setYColumn(nextPlotConfig.yColumn);
    setColorColumn(null);
    setXErrorColumn(null);
    setYErrorColumn(null);
    setLogX(false);
    setLogY(false);
    setPlotAxisState({ xRange: null, yRange: null });
    setAppliedPlotConfig(nextPlotConfig);
    setAppliedPlotFilters(normalizedFilters);
    dispatch(showNotification("Annotation defaults restored"));
  };

  const handleDownloadCsv = () => {
    const query = new URLSearchParams({
      columns: selectedColumns.join(","),
      sortBy: tableState.sortBy || "",
      sortOrder: tableState.sortOrder,
      filters: JSON.stringify(normalizedFilters),
      format: "csv",
      groupIDs,
    });
    window.open(`/api/source_table?${query.toString()}`, "_blank");
  };

  const handleSavePreset = () => {
    const name = presetInput.trim();
    if (!name) {
      dispatch(showNotification("Preset name is required", "error"));
      return;
    }
    const nextPresets = { ...presets, [name]: selectedColumns };
    setPresets(nextPresets);
    savePresets(nextPresets);
    setPresetName(name);
    dispatch(showNotification(`Saved preset "${name}"`));
  };

  const handleLoadPreset = (name) => {
    if (!name || !presets[name]) {
      return;
    }
    setPresetName(name);
    setPresetInput(name);
    setSelectedColumns(presets[name]);
  };

  const handleDeletePreset = () => {
    if (!presetName) {
      return;
    }
    const nextPresets = { ...presets };
    delete nextPresets[presetName];
    setPresets(nextPresets);
    savePresets(nextPresets);
    setPresetName("");
    setPresetInput("");
    dispatch(showNotification("Preset deleted"));
  };

  const handleRefreshPlot = () => {
    const nextPlotConfig = {
      xColumn,
      yColumn,
      colorColumn,
      xErrorColumn,
      yErrorColumn,
      logX,
      logY,
    };
    setAppliedPlotConfig(nextPlotConfig);
    setAppliedPlotFilters(normalizedFilters);
    setPlotRefresh((current) => current + 1);
  };

  const handleApplyBuiltinPreset = (name) => {
    if (name !== LONG_TE_PRESET) return;
    const presetFilters = recentLongTeFilters(mjdNow()).map((filterItem) => ({
      ...createFilter(),
      ...filterItem,
    }));
    setFilters(presetFilters);
    onViewChange("plot");
    setAppliedPlotConfig({
      xColumn,
      yColumn,
      colorColumn,
      xErrorColumn,
      yErrorColumn,
      logX,
      logY,
    });
    setAppliedPlotFilters(presetFilters);
    setPlotRefresh((current) => current + 1);
  };

  if (loadingMetadata && !metadata) {
    return (
      <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Grid container spacing={2} columns={12} sx={{ p: 2 }}>
      <Grid size={12}>
        <Card>
          <CardContent>
            <Box
              sx={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "flex-start",
                gap: 2,
                flexWrap: "wrap",
              }}
            >
              <Box>
                <Typography variant="body2" color="text.secondary">
                  {metadata?.totalRows.toLocaleString() ?? 0} saved sources in{" "}
                  {activeTeam?.name}
                </Typography>
              </Box>
              <Stack direction="row" spacing={1} sx={{ flexWrap: "wrap" }}>
                {!isPlot && (
                  <Button
                    secondary
                    onClick={handleDownloadCsv}
                    endIcon={<DownloadIcon />}
                  >
                    Download CSV
                  </Button>
                )}
                <Button secondary onClick={handleResetDefaultParameters}>
                  Restore defaults
                </Button>
                <Button
                  primary
                  async
                  loading={refreshing}
                  onClick={handleRefresh}
                  endIcon={<RefreshIcon />}
                >
                  Refresh
                </Button>
              </Stack>
            </Box>
          </CardContent>
        </Card>
      </Grid>

      <Grid size={12}>
        <Card>
          <CardContent>
            <Grid container spacing={2}>
              {!isPlot && (
                <Grid size={{ xs: 12, md: 4 }}>
                  <Autocomplete
                    multiple
                    options={metadata?.columns || []}
                    value={selectedColumns}
                    onChange={(_, values) => {
                      setPresetName("");
                      const deduped = Array.from(
                        new Set(["obj_id", ...values]),
                      );
                      setSelectedColumns(deduped);
                    }}
                    renderInput={(params) => (
                      <TextField {...params} label="Visible table columns" />
                    )}
                  />
                </Grid>
              )}
              {isPlot && (
                <>
                  <Grid size={{ xs: 12, md: 2 }}>
                    <Autocomplete
                      options={numericColumns}
                      value={xColumn}
                      onChange={(_, value) => setXColumn(value)}
                      renderInput={(params) => (
                        <TextField {...params} label="Plot X column" />
                      )}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, md: 1 }}>
                    <Autocomplete
                      options={errorOptions}
                      value={xErrorColumn ?? BLANK_OPTION}
                      onChange={(_, value) =>
                        setXErrorColumn(
                          value === BLANK_OPTION ? null : value || null,
                        )
                      }
                      getOptionLabel={getDropdownOptionLabel}
                      isOptionEqualToValue={(option, value) => option === value}
                      renderOption={(props, option) => (
                        <li {...props}>
                          {option === BLANK_OPTION ? (
                            <span>&nbsp;</span>
                          ) : (
                            option
                          )}
                        </li>
                      )}
                      renderInput={(params) => (
                        <TextField {...params} label="X error" />
                      )}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, md: 2 }}>
                    <Autocomplete
                      options={numericColumns}
                      value={yColumn}
                      onChange={(_, value) => setYColumn(value)}
                      renderInput={(params) => (
                        <TextField {...params} label="Plot Y column" />
                      )}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, md: 1 }}>
                    <Autocomplete
                      options={errorOptions}
                      value={yErrorColumn ?? BLANK_OPTION}
                      onChange={(_, value) =>
                        setYErrorColumn(
                          value === BLANK_OPTION ? null : value || null,
                        )
                      }
                      getOptionLabel={getDropdownOptionLabel}
                      isOptionEqualToValue={(option, value) => option === value}
                      renderOption={(props, option) => (
                        <li {...props}>
                          {option === BLANK_OPTION ? (
                            <span>&nbsp;</span>
                          ) : (
                            option
                          )}
                        </li>
                      )}
                      renderInput={(params) => (
                        <TextField {...params} label="Y error" />
                      )}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, md: 2 }}>
                    <Autocomplete
                      options={colorOptions}
                      value={colorColumn ?? BLANK_OPTION}
                      onChange={(_, value) =>
                        setColorColumn(
                          value === BLANK_OPTION ? null : value || null,
                        )
                      }
                      getOptionLabel={getDropdownOptionLabel}
                      isOptionEqualToValue={(option, value) => option === value}
                      renderOption={(props, option) => (
                        <li {...props}>
                          {option === BLANK_OPTION ? (
                            <span>&nbsp;</span>
                          ) : (
                            option
                          )}
                        </li>
                      )}
                      renderInput={(params) => (
                        <TextField {...params} label="Color by" />
                      )}
                    />
                  </Grid>
                  <Grid size={12}>
                    <Stack
                      direction="row"
                      spacing={2}
                      sx={{ flexWrap: "wrap" }}
                    >
                      <FormControlLabel
                        control={
                          <Checkbox
                            checked={logX}
                            onChange={(event) => setLogX(event.target.checked)}
                          />
                        }
                        label="Log X"
                      />
                      <FormControlLabel
                        control={
                          <Checkbox
                            checked={logY}
                            onChange={(event) => setLogY(event.target.checked)}
                          />
                        }
                        label="Log Y"
                      />
                    </Stack>
                  </Grid>
                </>
              )}
              {isPlot && (
                <Grid size={12}>
                  <Stack
                    direction="row"
                    spacing={1.5}
                    sx={{ alignItems: "center", flexWrap: "wrap" }}
                  >
                    <>
                      <Tooltip title="Refresh Plot applies the current axis, color, error-bar, log-scale, and filter settings to the scatter plot without changing the paginated table behavior.">
                        <Button
                          secondary
                          onClick={handleRefreshPlot}
                          endIcon={<RefreshIcon />}
                        >
                          Refresh Plot
                        </Button>
                      </Tooltip>
                      <Tooltip title="Tip: zoom and pan in the scatter plot, tweak filters or color choices, then use Refresh Plot when you want the plot to catch up. Clicking a point opens that source in a new tab.">
                        <IconButton size="small">
                          <HelpOutlineIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    </>
                  </Stack>
                </Grid>
              )}
              {!isPlot && (
                <Grid size={12}>
                  <Typography variant="h6" gutterBottom>
                    Column Presets
                  </Typography>
                  <Grid container spacing={2} sx={{ alignItems: "center" }}>
                    <Grid size={{ xs: 12, md: 3 }}>
                      <TextField
                        fullWidth
                        label="Preset name"
                        value={presetInput}
                        onChange={(event) => setPresetInput(event.target.value)}
                      />
                    </Grid>
                    <Grid size={{ xs: 12, md: 3 }}>
                      <TextField
                        fullWidth
                        select
                        label="Saved presets"
                        value={presetName}
                        onChange={(event) =>
                          handleLoadPreset(event.target.value)
                        }
                      >
                        <MenuItem value="">None</MenuItem>
                        {Object.keys(presets).map((name) => (
                          <MenuItem key={name} value={name}>
                            {name}
                          </MenuItem>
                        ))}
                      </TextField>
                    </Grid>
                    <Grid size={{ xs: 12, md: 6 }}>
                      <Stack
                        direction="row"
                        spacing={1}
                        useFlexGap
                        sx={{ flexWrap: "wrap" }}
                      >
                        <Button
                          secondary
                          onClick={handleSavePreset}
                          endIcon={<SaveIcon />}
                        >
                          Save preset
                        </Button>
                        <Button
                          secondary
                          onClick={() => handleLoadPreset(presetInput)}
                        >
                          Load preset
                        </Button>
                        <Button secondary onClick={handleDeletePreset}>
                          Delete preset
                        </Button>
                      </Stack>
                    </Grid>
                  </Grid>
                </Grid>
              )}
              <Grid size={12}>
                <Typography variant="h6" gutterBottom>
                  Filters
                </Typography>
                <Stack spacing={2}>
                  {filters.map((filterItem) => {
                    const operators = getOperatorsForColumn(filterItem.column);
                    return (
                      <Grid
                        container
                        spacing={1}
                        sx={{ alignItems: "center" }}
                        key={filterItem.id}
                      >
                        <Grid size={{ xs: 12, md: 4 }}>
                          <Autocomplete
                            options={metadata?.columns || []}
                            value={filterItem.column}
                            slotProps={{
                              popper: {
                                sx: {
                                  minWidth: "min(24rem, calc(100vw - 32px))",
                                  maxWidth: "calc(100vw - 32px)",
                                  "& .MuiAutocomplete-option": {
                                    whiteSpace: "normal",
                                    overflowWrap: "anywhere",
                                  },
                                },
                              },
                            }}
                            onChange={(_, value) => {
                              const nextOperator =
                                getOperatorsForColumn(value)[0] || "=";
                              setFilters((current) =>
                                current.map((item) =>
                                  item.id === filterItem.id
                                    ? {
                                        ...item,
                                        column: value || "",
                                        op: nextOperator,
                                      }
                                    : item,
                                ),
                              );
                            }}
                            renderInput={(params) => (
                              <TextField {...params} label="Column" />
                            )}
                          />
                        </Grid>
                        <Grid size={{ xs: 12, md: 2 }}>
                          <TextField
                            fullWidth
                            select
                            label="Operator"
                            value={filterItem.op}
                            onChange={(event) =>
                              setFilters((current) =>
                                current.map((item) =>
                                  item.id === filterItem.id
                                    ? { ...item, op: event.target.value }
                                    : item,
                                ),
                              )
                            }
                          >
                            {operators.map((operator) => (
                              <MenuItem key={operator} value={operator}>
                                {operator}
                              </MenuItem>
                            ))}
                          </TextField>
                        </Grid>
                        <Grid
                          size={{
                            xs: 12,
                            md: filterItem.op === "between" ? 2 : 5,
                          }}
                        >
                          <TextField
                            fullWidth
                            label="Value"
                            value={filterItem.value}
                            onChange={(event) =>
                              setFilters((current) =>
                                current.map((item) =>
                                  item.id === filterItem.id
                                    ? { ...item, value: event.target.value }
                                    : item,
                                ),
                              )
                            }
                          />
                        </Grid>
                        {filterItem.op === "between" && (
                          <Grid size={{ xs: 12, md: 2 }}>
                            <TextField
                              fullWidth
                              label="And"
                              value={filterItem.value2}
                              onChange={(event) =>
                                setFilters((current) =>
                                  current.map((item) =>
                                    item.id === filterItem.id
                                      ? { ...item, value2: event.target.value }
                                      : item,
                                  ),
                                )
                              }
                            />
                          </Grid>
                        )}
                        <Grid size={{ xs: 12, md: 1 }}>
                          <IconButton
                            onClick={() =>
                              setFilters((current) =>
                                current.filter(
                                  (item) => item.id !== filterItem.id,
                                ),
                              )
                            }
                          >
                            <DeleteIcon />
                          </IconButton>
                        </Grid>
                      </Grid>
                    );
                  })}
                  <Stack
                    direction="row"
                    spacing={1}
                    useFlexGap
                    sx={{ flexWrap: "wrap" }}
                  >
                    <Button
                      secondary
                      onClick={() =>
                        setFilters((current) => [...current, createFilter()])
                      }
                      endIcon={<AddIcon />}
                    >
                      Add filter
                    </Button>
                    {builtinPresets(metadata?.columns ?? EMPTY_COLUMNS).map(
                      (name) => (
                        <Tooltip
                          key={name}
                          title="Replace the filters with tE above 100 days and t0 in the last three years, and plot them."
                        >
                          <Button
                            secondary
                            onClick={() => handleApplyBuiltinPreset(name)}
                          >
                            {name}
                          </Button>
                        </Tooltip>
                      ),
                    )}
                  </Stack>
                </Stack>
              </Grid>
            </Grid>
          </CardContent>
        </Card>
      </Grid>

      <Grid size={12}>
        <Card>
          <CardContent>
            <Box>
              {!isPlot ? (
                loadingTable && tableState.data.length === 0 ? (
                  <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
                    <CircularProgress />
                  </Box>
                ) : (
                  <Box>
                    <Stack
                      direction="row"
                      spacing={1}
                      sx={{ mb: 1, alignItems: "center" }}
                    >
                      <Typography variant="body2" color="text.secondary">
                        Table
                      </Typography>
                      <Tooltip title="Tip: the table keeps the current paginated backend behavior. Filters and visible columns update it immediately, and the CSV export follows the current visible columns and filter set.">
                        <IconButton size="small">
                          <HelpOutlineIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    </Stack>
                    <SourceExplorerTable
                      columns={tableState.columns}
                      data={tableState.data}
                      totalRows={tableState.totalRows}
                      pageNumber={tableState.pageNumber}
                      numPerPage={tableState.numPerPage}
                      sortBy={tableState.sortBy}
                      sortOrder={tableState.sortOrder}
                      onTableChange={(action, tableMeta) => {
                        if (action === "changePage") {
                          fetchTable({
                            columns: selectedColumns,
                            pageNumber: tableMeta.page + 1,
                          });
                        }
                        if (action === "changeRowsPerPage") {
                          fetchTable({
                            columns: selectedColumns,
                            pageNumber: 1,
                            numPerPage: tableMeta.rowsPerPage,
                          });
                        }
                        if (action === "sort") {
                          if (tableMeta.sortOrder.direction === "none") {
                            fetchTable({
                              columns: selectedColumns,
                              pageNumber: 1,
                              sortBy: null,
                              sortOrder: "asc",
                            });
                            return;
                          }
                          fetchTable({
                            columns: selectedColumns,
                            pageNumber: 1,
                            sortBy: tableMeta.sortOrder.name,
                            sortOrder: tableMeta.sortOrder.direction,
                          });
                        }
                      }}
                    />
                  </Box>
                )
              ) : loadingPlot && plotState.data.length === 0 ? (
                <Box sx={{ display: "flex", justifyContent: "center", p: 4 }}>
                  <CircularProgress />
                </Box>
              ) : (
                <Box>
                  <Stack
                    direction="row"
                    spacing={1}
                    sx={{ mb: 1, alignItems: "center" }}
                  >
                    <Typography variant="body2" color="text.secondary">
                      Scatter plot
                    </Typography>
                    {plotState.totalRows > plotState.data.length && (
                      <Typography variant="body2" color="text.secondary">
                        Showing {plotState.data.length.toLocaleString()} of{" "}
                        {plotState.totalRows.toLocaleString()} sources
                      </Typography>
                    )}
                    <Tooltip title="Tip: use l vs b for a Galactic sky view, add *_err fields for error bars, and use Refresh Plot after changing filters if you want the plot dataset to update.">
                      <IconButton size="small">
                        <HelpOutlineIcon fontSize="small" />
                      </IconButton>
                    </Tooltip>
                  </Stack>
                  <Suspense fallback={<CircularProgress />}>
                    <SourceExplorerPlot
                      columns={plotState.columns}
                      data={plotState.data}
                      xColumn={appliedPlotConfig.xColumn}
                      yColumn={appliedPlotConfig.yColumn}
                      colorColumn={appliedPlotConfig.colorColumn}
                      colorType={
                        appliedPlotConfig.colorColumn
                          ? metadataByName[appliedPlotConfig.colorColumn]?.type
                          : null
                      }
                      xErrorColumn={appliedPlotConfig.xErrorColumn}
                      yErrorColumn={appliedPlotConfig.yErrorColumn}
                      logX={appliedPlotConfig.logX}
                      logY={appliedPlotConfig.logY}
                      axisState={plotAxisState}
                      onAxisStateChange={handlePlotAxisStateChange}
                    />
                  </Suspense>
                </Box>
              )}
            </Box>
          </CardContent>
        </Card>
      </Grid>
    </Grid>
  );
}

SourceAnnotationPanel.propTypes = {
  view: PropTypes.oneOf(["table", "plot"]),
  onViewChange: PropTypes.func,
};
