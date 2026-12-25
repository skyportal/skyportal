import { useState } from "react";
import { Link } from "react-router-dom";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import Paper from "@mui/material/Paper";
import Chip from "@mui/material/Chip";
import Box from "@mui/material/Box";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";

import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import {
  type DateRange,
  reasonOf,
  StatusHeader,
  StatusTiles,
  TimeWindowControl,
  windowMs,
} from "../StatusSummary";
import { durationColumn } from "../followup_request/columns";
import DefaultAnalysesTable from "./DefaultAnalysesTable";
import { useGetAnalysesQuery } from "../../ducks/source";
import { statusMessageSummary } from "../../utils/format";

dayjs.extend(utc);

const COMPLETED_COLOR = "#2e7d32";
const ACTIVE_COLOR = "#ed6c02";
const FAILED_COLOR = "#d32f2f";

const ACTIVE_STATUSES = ["queued", "pending", "running"];

const statusColor = (status: string) => {
  if (status === "completed") return "success";
  if (ACTIVE_STATUSES.includes(status)) return "warning";
  return "error";
};

const STATUS_BUCKETS: { status: string; label: string; color: string }[] = [
  { status: "completed", label: "Completed", color: COMPLETED_COLOR },
  { status: "queued", label: "Queued", color: "#0288d1" },
  { status: "pending", label: "Pending", color: ACTIVE_COLOR },
  { status: "failure", label: "Failed", color: FAILED_COLOR },
  { status: "cancelled", label: "Cancelled", color: "#757575" },
  { status: "timed_out", label: "Timed out", color: "#9e6f00" },
];
const OTHER_COLOR = "#bdbdbd";

const bucketOf = (status: string) =>
  STATUS_BUCKETS.some((b) => b.status === status) ? status : "other";

// Statuses whose messages are always listed when selected; others only when
// their analyses carry more than one distinct message.
const DETAILED_STATUSES = ["failure", "timed_out", "cancelled", "other"];

interface StatusCount {
  status: string;
  message: string;
  count: number;
  slowest: number | null;
}

interface AnalysisHealthProps {
  statusCounts: StatusCount[];
  loading: boolean;
  windowKey: string;
  onWindowChange: (windowKey: string) => void;
  range: DateRange;
  onRangeChange: (changes: DateRange) => void;
  status: string;
  onStatusChange: (status: string) => void;
  reason: string;
  onReasonChange: (reason: string) => void;
}

const AnalysisHealth = ({
  statusCounts,
  loading,
  windowKey,
  onWindowChange,
  range,
  onRangeChange,
  status,
  onStatusChange,
  reason,
  onReasonChange,
}: AnalysisHealthProps) => {
  const counts: Record<string, number> = {};
  statusCounts.forEach((row) => {
    const bucket = bucketOf(row.status);
    counts[bucket] = (counts[bucket] || 0) + row.count;
  });
  const total = statusCounts.reduce((sum, row) => sum + row.count, 0);

  const slices = STATUS_BUCKETS.map((b) => ({
    label: b.label,
    value: b.status,
    count: counts[b.status] || 0,
    color: b.color,
  }));
  if (counts["other"]) {
    slices.push({
      label: "Other",
      value: "other",
      count: counts["other"],
      color: OTHER_COLOR,
    });
  }

  const messages: Record<string, number> = {};
  statusCounts
    .filter((row) => bucketOf(row.status) === status)
    .forEach((row) => {
      messages[row.message] = (messages[row.message] || 0) + row.count;
    });
  const breakdown = Object.entries(messages).map(([label, count]) => ({
    label,
    count,
  }));

  return (
    <Paper sx={{ p: 2 }}>
      <StatusHeader title="Analysis health">
        <TimeWindowControl
          value={windowKey}
          onChange={onWindowChange}
          customRange={{
            ...range,
            label: "Last activity",
            onChange: onRangeChange,
          }}
        />
      </StatusHeader>
      <Box sx={{ mt: 2 }}>
        <StatusTiles
          selected={status}
          onSelect={onStatusChange}
          failed={["failure", "timed_out"]}
          slowest={Math.max(0, ...statusCounts.map((row) => row.slowest ?? 0))}
          emptyLabel="No analyses in this window."
          breakdown={
            DETAILED_STATUSES.includes(status) || breakdown.length > 1
              ? breakdown
              : undefined
          }
          reason={reason}
          onReasonSelect={onReasonChange}
          tiles={[
            { label: "All", value: "", color: "text.primary", count: total },
            ...slices,
          ].map((tile) => ({
            ...tile,
            count: loading ? undefined : tile.count,
          }))}
        />
      </Box>
    </Paper>
  );
};

const AnalysisRequestsToolbar = () => (
  <DataGridToolbar title="Analysis Requests" />
);

const AnalysisRequestList = () => {
  const [now] = useState(() => Date.now());
  const [windowKey, setWindowKey] = useState("24h");
  const [range, setRange] = useState<DateRange>({});
  const [status, setStatus] = useState("");
  const [reason, setReason] = useState("");
  const [paginationModel, setPaginationModel] = useState({
    page: 0,
    pageSize: 25,
  });
  const [sortModel, setSortModel] = useState<any[]>([
    { field: "created_at", sort: "desc" },
  ]);
  const resetPage = () => setPaginationModel({ ...paginationModel, page: 0 });

  const ms = windowMs(windowKey);
  const countParams =
    windowKey === "custom"
      ? { startDate: range.startDate, endDate: range.endDate }
      : ms !== Infinity
        ? { startDate: new Date(now - ms).toISOString() }
        : {};
  const { data: countData, isFetching: countsFetching } = useGetAnalysesQuery({
    analysis_resource_type: "obj",
    params: { ...countParams, statusCounts: true },
  });
  const statusCounts: StatusCount[] = (countData as any)?.statusCounts ?? [];

  // Ignore a reason the window no longer holds.
  const activeReason = statusCounts.some(
    (row) =>
      (!status || bucketOf(row.status) === status) &&
      reasonOf(row.message) === reason,
  )
    ? reason
    : "";

  const { data, isFetching } = useGetAnalysesQuery({
    analysis_resource_type: "obj",
    params: {
      ...countParams,
      status: status || undefined,
      statusReason: activeReason || undefined,
      pageNumber: paginationModel.page + 1,
      numPerPage: paginationModel.pageSize,
      sortBy: sortModel[0]?.field ?? "created_at",
      sortOrder: sortModel[0]?.sort ?? "desc",
    },
  });
  const rows = (data as any)?.analyses ?? [];
  const totalMatches = (data as any)?.totalMatches ?? 0;

  const renderObj = (params: any) => (
    <Link to={`/source/${params.row.obj_id}`} role="link">
      {params.row.obj_id}
    </Link>
  );

  const renderStatus = (params: any) => (
    <Chip
      size="small"
      variant="outlined"
      label={params.row.status}
      color={statusColor(params.row.status) as any}
    />
  );

  const renderLink = (params: any) => (
    <Link
      to={`/source/${params.row.obj_id}/analysis/${params.row.id}`}
      role="link"
    >
      view
    </Link>
  );

  const columns: any[] = [
    {
      field: "obj_id",
      headerName: "Object",
      flex: 1,
      minWidth: 140,
      renderCell: renderObj,
    },
    {
      field: "analysis_service_name",
      headerName: "Service",
      flex: 1,
      minWidth: 160,
      sortable: false,
    },
    {
      field: "status",
      headerName: "Status",
      flex: 1,
      minWidth: 120,
      renderCell: renderStatus,
    },
    {
      field: "status_message",
      headerName: "Message",
      flex: 1.5,
      minWidth: 200,
      sortable: false,
      renderCell: (params: any) =>
        statusMessageSummary(params.row.status_message),
    },
    {
      field: "created_at",
      headerName: "Created",
      flex: 1,
      minWidth: 150,
      valueFormatter: (value: string) =>
        dayjs.utc(value).format("YYYY-MM-DD HH:mm"),
    },
    durationColumn,
    {
      field: "link",
      headerName: " ",
      minWidth: 70,
      filterable: false,
      sortable: false,
      renderCell: renderLink,
    },
  ];

  return (
    <>
      <AnalysisHealth
        statusCounts={statusCounts}
        loading={countsFetching}
        windowKey={windowKey}
        onWindowChange={(value) => {
          setWindowKey(value);
          resetPage();
        }}
        range={range}
        onRangeChange={(changes) => {
          setRange({ ...range, ...changes });
          resetPage();
        }}
        status={status}
        onStatusChange={(value) => {
          setStatus(value);
          setReason("");
          resetPage();
        }}
        reason={activeReason}
        onReasonChange={(value) => {
          setReason(value);
          resetPage();
        }}
      />
      <StyledDataGrid
        autoHeight
        loading={isFetching}
        rows={rows}
        localeText={{
          noRowsLabel: "No analyses match this window and status.",
        }}
        columns={columns}
        showToolbar
        slots={{ toolbar: AnalysisRequestsToolbar }}
        paginationMode="server"
        rowCount={totalMatches}
        paginationModel={paginationModel}
        onPaginationModelChange={setPaginationModel}
        sortingMode="server"
        sortModel={sortModel}
        onSortModelChange={(model: any[]) => {
          setSortModel(model);
          resetPage();
        }}
      />
    </>
  );
};

const AnalysisRequestPage = () => {
  const [tabIndex, setTabIndex] = useState(0);

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Tabs
        value={tabIndex}
        onChange={(_e, v) => setTabIndex(v)}
        sx={{ borderBottom: 1, borderColor: "divider" }}
      >
        <Tab label="Analysis Requests" />
        <Tab label="Default Analyses" />
      </Tabs>
      {tabIndex === 0 ? <AnalysisRequestList /> : <DefaultAnalysesTable />}
    </Box>
  );
};

export default AnalysisRequestPage;
