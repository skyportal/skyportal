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

// SkyPortal timestamps are naive UTC; append Z so they parse as UTC, not local.
const parseUTC = (ts?: string): number => {
  if (!ts) return NaN;
  const s = /[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`;
  return new Date(s).getTime();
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

const messageOf = (analysis: any) =>
  statusMessageSummary(analysis.status_message) || "No message";

interface AnalysisHealthProps {
  analyses: any[];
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
  analyses,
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
  analyses.forEach((a: any) => {
    const bucket = bucketOf(a.status);
    counts[bucket] = (counts[bucket] || 0) + 1;
  });
  const total = analyses.length;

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
  analyses
    .filter((a: any) => bucketOf(a.status) === status)
    .forEach((a: any) => {
      const message = messageOf(a);
      messages[message] = (messages[message] || 0) + 1;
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
  const { data: analyses, isLoading } = useGetAnalysesQuery({
    analysis_resource_type: "obj",
    params: {},
  });
  const [now] = useState(() => Date.now());
  const [windowKey, setWindowKey] = useState("24h");
  const [range, setRange] = useState<DateRange>({});
  const [status, setStatus] = useState("");
  const [reason, setReason] = useState("");

  const ms = windowMs(windowKey);
  const inWindow = ((analyses as any[]) || []).filter((a: any) => {
    const t = parseUTC(a.last_activity || a.created_at);
    if (windowKey !== "custom") return !(now - t > ms);
    return (
      !(range.startDate && t < Date.parse(range.startDate)) &&
      !(range.endDate && t > Date.parse(range.endDate))
    );
  });
  const inStatus = status
    ? inWindow.filter((a: any) => bucketOf(a.status) === status)
    : inWindow;
  // Ignore a reason the window no longer holds.
  const activeReason = inStatus.some(
    (a: any) => reasonOf(messageOf(a)) === reason,
  )
    ? reason
    : "";
  const rows = activeReason
    ? inStatus.filter((a: any) => reasonOf(messageOf(a)) === activeReason)
    : inStatus;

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
        analyses={inWindow}
        loading={isLoading}
        windowKey={windowKey}
        onWindowChange={setWindowKey}
        range={range}
        onRangeChange={(changes) => setRange({ ...range, ...changes })}
        status={status}
        onStatusChange={(value) => {
          setStatus(value);
          setReason("");
        }}
        reason={activeReason}
        onReasonChange={setReason}
      />
      <StyledDataGrid
        autoHeight
        loading={isLoading}
        rows={rows}
        localeText={{
          noRowsLabel: "No analyses match this window and status.",
        }}
        columns={columns}
        showToolbar
        slots={{ toolbar: AnalysisRequestsToolbar }}
        initialState={{
          sorting: { sortModel: [{ field: "created_at", sort: "desc" }] },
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
