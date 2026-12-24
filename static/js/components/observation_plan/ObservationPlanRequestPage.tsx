import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Typography from "@mui/material/Typography";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import SegmentedControl from "../SegmentedControl";
import { useGetDefaultObservationPlansQuery } from "../../ducks/default_observation_plans";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { useGetAllObservationPlanRequestsQuery } from "../../ducks/observationPlans";
import { useGetProfileQuery } from "../../ducks/profile";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import DefaultObservationPlanTable from "./DefaultObservationPlanTable";
import { PLANNED_STATUSES } from "./planStatuses";

const Plot: any = createPlotlyComponent(Plotly);

const HOUR_MS = 3600 * 1000;
const DAY_MS = 24 * HOUR_MS;
const HEALTH_WINDOWS = [
  { value: DAY_MS, label: "24 hours" },
  { value: 7 * DAY_MS, label: "7 days" },
  { value: 30 * DAY_MS, label: "30 days" },
];
const COMPLETED_COLOR = "#2e7d32";
const ACTIVE_COLOR = "#ed6c02";
const FAILED_COLOR = "#d32f2f";

const ACTIVE_STATUSES = ["pending submission", "running"];

const statusKind = (status?: string) => {
  if (!status) return "failed";
  if (PLANNED_STATUSES.includes(status)) return "done";
  if (ACTIVE_STATUSES.includes(status)) return "active";
  return "failed";
};

const statusColor = (status?: string) => {
  const kind = statusKind(status);
  if (kind === "done") return "success";
  if (kind === "active") return "warning";
  return "error";
};

// SkyPortal timestamps are naive UTC; append Z so they parse as UTC, not local.
const parseUTC = (ts?: string): number => {
  if (!ts) return NaN;
  const s = /[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`;
  return new Date(s).getTime();
};

const HealthTile = ({
  label,
  value,
  color,
}: {
  label: string;
  value: number;
  color?: string;
}) => (
  <Paper
    variant="outlined"
    sx={{ py: 1, px: 2, textAlign: "center", minWidth: "6.5rem" }}
  >
    <Typography variant="h5" sx={{ color }}>
      {value}
    </Typography>
    <Typography variant="caption">{label}</Typography>
  </Paper>
);

const ObservationPlanHealth = ({ requests }: { requests: any[] }) => {
  const [now] = useState(() => Date.now());
  const [windowMs, setWindowMs] = useState<number>(7 * DAY_MS);

  const { tiles, total, slowest } = useMemo(() => {
    const cutoff = now - windowMs;
    const recent = requests.filter((r) => parseUTC(r.created_at) >= cutoff);
    const counts = { done: 0, active: 0, failed: 0 };
    let slowestSeconds = 0;
    recent.forEach((r) => {
      counts[statusKind(r.status) as keyof typeof counts] += 1;
      const secs = (parseUTC(r.modified) - parseUTC(r.created_at)) / 1000;
      if (Number.isFinite(secs) && secs > slowestSeconds) slowestSeconds = secs;
    });
    return {
      tiles: [
        { label: "Complete", value: counts.done, color: COMPLETED_COLOR },
        { label: "In progress", value: counts.active, color: ACTIVE_COLOR },
        { label: "Failed", value: counts.failed, color: FAILED_COLOR },
      ],
      total: recent.length,
      slowest: slowestSeconds,
    };
  }, [requests, windowMs, now]);

  const nonZero = tiles.filter((t) => t.value > 0);

  return (
    <Paper sx={{ p: 2 }}>
      <Box
        sx={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 1,
        }}
      >
        <Typography variant="h6">Queue health</Typography>
        <SegmentedControl
          value={windowMs}
          onChange={setWindowMs}
          options={HEALTH_WINDOWS}
        />
      </Box>
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          gap: 2,
          alignItems: "center",
          mt: 1,
        }}
      >
        <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap" }}>
          <HealthTile label="Total" value={total} />
          {nonZero.map((s) => (
            <HealthTile
              key={s.label}
              label={s.label}
              value={s.value}
              color={s.color}
            />
          ))}
          <HealthTile label="Slowest (min)" value={Math.round(slowest / 60)} />
        </Box>
        <Box sx={{ flex: "1 1 260px", minWidth: 240 }}>
          {total === 0 ? (
            <Typography variant="body2" color="text.secondary">
              No observation plan requests in this window
            </Typography>
          ) : (
            <Plot
              data={[
                {
                  type: "pie",
                  hole: 0.4,
                  labels: nonZero.map((s) => s.label),
                  values: nonZero.map((s) => s.value),
                  marker: { colors: nonZero.map((s) => s.color) },
                  textinfo: "label+value",
                  sort: false,
                },
              ]}
              layout={{
                height: 230,
                margin: { t: 10, b: 10, l: 10, r: 10 },
                showlegend: false,
              }}
              config={{ displayModeBar: false }}
              style={{ width: "100%" }}
            />
          )}
        </Box>
      </Box>
    </Paper>
  );
};

const ObservationPlanRequestsToolbar = () => (
  <DataGridToolbar title="Observation Plan Requests" />
);

const ObservationPlanRequestPage = () => {
  const [tabIndex, setTabIndex] = useState(0);
  const { data } = useGetAllObservationPlanRequestsQuery({ numPerPage: 500 });
  const { data: defaultObservationPlanList = [] } =
    useGetDefaultObservationPlansQuery();
  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: currentUser } = useGetProfileQuery();
  const requests = useMemo(() => (data?.requests as any[]) || [], [data]);
  const managePermission =
    currentUser?.permissions?.includes("System admin") ||
    currentUser?.permissions?.includes("Manage observation plans") ||
    false;

  const rows = useMemo(
    () =>
      requests.map((r) => ({
        ...r,
        scheduler: r.payload?.scheduler || "gwemopt",
        localization_name: r.payload?.localization_name || "",
        queue_name: r.payload?.queue_name || "",
        duration_s: Math.round(
          (parseUTC(r.modified) - parseUTC(r.created_at)) / 1000,
        ),
      })),
    [requests],
  );

  const renderEvent = (params: any) =>
    params.row.dateobs ? (
      <Link to={`/gcn_events/${params.row.dateobs}`} role="link">
        {params.row.dateobs}
      </Link>
    ) : (
      ""
    );

  const renderStatus = (params: any) => (
    <Tooltip title={params.row.status || ""}>
      <Chip
        size="small"
        variant="outlined"
        label={(params.row.status || "").slice(0, 34)}
        color={statusColor(params.row.status) as any}
      />
    </Tooltip>
  );

  const columns: any[] = [
    { field: "id", headerName: "ID", width: 80 },
    {
      field: "dateobs",
      headerName: "Event",
      flex: 1,
      minWidth: 170,
      renderCell: renderEvent,
    },
    { field: "instrument_name", headerName: "Instrument", minWidth: 110 },
    { field: "scheduler", headerName: "Scheduler", minWidth: 110 },
    {
      field: "localization_name",
      headerName: "Skymap",
      flex: 1,
      minWidth: 200,
    },
    {
      field: "status",
      headerName: "Status",
      flex: 1,
      minWidth: 180,
      renderCell: renderStatus,
    },
    { field: "duration_s", headerName: "Duration (s)", minWidth: 110 },
    { field: "created_at", headerName: "Created", flex: 1, minWidth: 170 },
  ];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Tabs
        value={tabIndex}
        onChange={(_event, value) => setTabIndex(value)}
        sx={{ borderBottom: 1, borderColor: "divider" }}
      >
        <Tab label="Observation Plan Requests" />
        <Tab label="Default Observation Plans" />
      </Tabs>
      {tabIndex === 0 && (
        <>
          <ObservationPlanHealth requests={requests} />
          <StyledDataGrid
            autoHeight
            rows={rows}
            columns={columns}
            getRowId={(row: any) => row.id}
            showToolbar
            slots={{ toolbar: ObservationPlanRequestsToolbar }}
            initialState={{
              sorting: { sortModel: [{ field: "created_at", sort: "desc" }] },
            }}
          />
        </>
      )}
      {tabIndex === 1 && (
        <DefaultObservationPlanTable
          default_observation_plans={defaultObservationPlanList}
          instruments={instrumentList}
          telescopes={telescopeList}
          managePermission={managePermission}
        />
      )}
    </Box>
  );
};

export default ObservationPlanRequestPage;
