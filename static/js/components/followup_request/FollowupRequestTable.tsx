import { useState } from "react";
import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";
import { ToolbarButton } from "@mui/x-data-grid";
import DownloadIcon from "@mui/icons-material/Download";
import EventNoteIcon from "@mui/icons-material/EventNote";
import LowPriorityIcon from "@mui/icons-material/LowPriority";
import WarningAmberIcon from "@mui/icons-material/WarningAmber";

import {
  type SchedulingCollision,
  useGetDuplicateSchedulingQuery,
} from "../../ducks/duplicateScheduling";
import { useGetInstrumentFormsQuery } from "../../ducks/instruments";
import { download } from "../../utils/download";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import EditFollowupRequestDialog from "./EditFollowupRequestDialog";
import FollowupPrioritizationDialog from "./FollowupPrioritizationDialog";
import FollowupRequestActions from "./FollowupRequestActions";
import FollowupScheduleDialog from "./FollowupScheduleDialog";
import WatcherButton from "./WatcherButton";
import JsonCell from "../JsonCell";
import { matchingTableSx } from "../source/AssociatedObjs";
import {
  actionsColumn,
  allocationColumn,
  groupColumn,
  objectColumn,
  requestedColumn,
  requesterColumn,
  statusColumn,
  transactionsColumn,
} from "./columns";

const CSV_FIRST_KEYS = ["start_date", "end_date", "priority"];

const csvValue = (value: any) => {
  if (Array.isArray(value)) return value.join("/");
  return typeof value === "string" ? value.replaceAll(",", "/") : value;
};

const downloadRequestsCsv = async (onDownload: () => Promise<any[]>) => {
  const data = await onDownload();
  if (!data?.length) return;
  const payloadKeys = [
    ...new Set(data.flatMap((request) => Object.keys(request.payload))),
  ];
  const keys = [
    ...CSV_FIRST_KEYS.filter((key) => payloadKeys.includes(key)),
    ...payloadKeys.filter((key) => !CSV_FIRST_KEYS.includes(key)),
  ];
  const head = [
    "obj_id",
    "created_at",
    "requester_id",
    "requester_name",
    "last_modified_by_id",
    ...keys.map((key) => `payload.${key}`),
    "status",
    "allocation_id",
    "allocation_pi",
    "allocation_group_id",
    "allocation_group_name",
    "allocation_types",
  ];
  const rows = data.map((request) =>
    [
      request.obj_id,
      request.created_at,
      request.requester.id,
      request.requester.username,
      request.last_modified_by_id,
      ...keys.map((key) =>
        key in request.payload ? request.payload[key] : "",
      ),
      request.status,
      request.allocation.id,
      request.allocation.pi,
      request.allocation.group.id,
      request.allocation.group.name,
      request.allocation.types,
    ]
      .map(csvValue)
      .join(","),
  );

  download(
    `${head.join(",")}\n${rows.join("\n")}`,
    "text/csv;charset=utf-8;",
    "followup_requests.csv",
  );
};

const ToolbarAction = ({
  title,
  onClick,
  children,
}: {
  title: string;
  onClick: () => void;
  children: any;
}) => (
  <Tooltip title={title}>
    <ToolbarButton aria-label={title} onClick={onClick}>
      {children}
    </ToolbarButton>
  </Tooltip>
);

// "GROUP on INSTR1, INSTR2" per group, for each of your requests another group overlaps.
const clashLabelsByRequest = (clashes: SchedulingCollision[]) => {
  const byRequest: Record<number, Record<string, Set<string>>> = {};
  clashes.forEach(({ request_ids, group_name, instrument_name }) => {
    request_ids.forEach((id) => {
      byRequest[id] ??= {};
      byRequest[id][group_name] ??= new Set();
      byRequest[id][group_name].add(instrument_name);
    });
  });
  return Object.fromEntries(
    Object.entries(byRequest).map(([id, groups]) => [
      id,
      Object.entries(groups).map(
        ([group, instruments]) => `${group} on ${[...instruments].join(", ")}`,
      ),
    ]),
  ) as Record<number, string[]>;
};

const FollowupRequestTableToolbar = ({
  onDownload,
  onSchedule,
  onPrioritize,
  clashCount,
}: {
  onDownload: () => void;
  onSchedule: () => void;
  onPrioritize: () => void;
  clashCount: number;
}) => (
  <DataGridToolbar
    title="Follow-up Requests"
    showExport={false}
    showQuickFilter={false}
    showExpandAll
  >
    {clashCount > 0 && (
      <Chip
        size="small"
        color="warning"
        variant="outlined"
        icon={<WarningAmberIcon />}
        label={`${clashCount} also scheduled by another group`}
        sx={{ mx: 1 }}
      />
    )}
    <ToolbarAction title="Download CSV" onClick={onDownload}>
      <DownloadIcon fontSize="small" />
    </ToolbarAction>
    <ToolbarAction title="Schedule" onClick={onSchedule}>
      <EventNoteIcon fontSize="small" />
    </ToolbarAction>
    <ToolbarAction title="Prioritize" onClick={onPrioritize}>
      <LowPriorityIcon fontSize="small" />
    </ToolbarAction>
  </DataGridToolbar>
);

const requestTypeOf = (request: any) =>
  request.payload?.request_type === "forced_photometry"
    ? "forced_photometry"
    : "triggered";

interface FollowupRequestTableProps {
  requests: any[];
  totalMatches: number;
  loading: boolean;
  paginationModel: { page: number; pageSize: number };
  onPaginationModelChange: (model: { page: number; pageSize: number }) => void;
  sortModel: any[];
  onSortModelChange: (model: any[]) => void;
  onDownload: () => Promise<any[]>;
}

const FollowupRequestTable = ({
  requests,
  totalMatches,
  loading,
  paginationModel,
  onPaginationModelChange,
  sortModel,
  onSortModelChange,
  onDownload,
}: FollowupRequestTableProps) => {
  const { data: instrumentFormParams = {} } = useGetInstrumentFormsQuery();
  const [dialog, setDialog] = useState<"schedule" | "prioritize" | null>(null);
  const [requestIdToEdit, setRequestIdToEdit] = useState<number | null>(null);
  const requestToEdit = requests.find(({ id }) => id === requestIdToEdit);
  // Polled: clashes come from other groups' requests, which don't refresh this page.
  const { data: clashes = [] } = useGetDuplicateSchedulingQuery(undefined, {
    pollingInterval: 5 * 60 * 1000,
  });
  const clashLabels = clashLabelsByRequest(clashes);
  const rowClashLabels = (row: any) => clashLabels[row.id] ?? [];
  // Only the objects shown on this page, so the count matches the chips in the rows.
  const shownClashCount = new Set(
    requests
      .filter((row) => rowClashLabels(row).length > 0)
      .map((row) => row.obj_id),
  ).size;

  const renderActions = (row: any, actions: "delete" | "update") => {
    const instrumentParams = instrumentFormParams[row.allocation.instrument_id];
    const methodsImplemented = instrumentParams?.methodsImplemented;
    return (
      <>
        {actions === "delete" && (
          <WatcherButton followupRequest={row} refresh />
        )}
        {methodsImplemented && (
          <FollowupRequestActions
            request={row}
            methodsImplemented={methodsImplemented}
            editable={
              !!methodsImplemented.update && requestTypeOf(row) === "triggered"
            }
            manualStatus={!!instrumentParams.manualStatus}
            refresh
            onEdit={setRequestIdToEdit}
            actions={actions}
          />
        )}
      </>
    );
  };

  const columns: any[] = [
    actionsColumn("update", "Edit", 60, (row: any) =>
      renderActions(row, "update"),
    ),
    {
      ...objectColumn,
      minWidth: 190,
      renderCell: ({ row, value }: any) => {
        const labels = rowClashLabels(row);
        return (
          <Box sx={{ py: 0.5 }}>
            <Link to={`/source/${row.obj_id}`}>{value}</Link>
            {labels.map((label) => (
              <Tooltip key={label} title={`Also scheduled by ${label}`}>
                <Chip
                  size="small"
                  color="warning"
                  variant="outlined"
                  icon={<WarningAmberIcon />}
                  label={label}
                  sx={{ display: "flex", width: "fit-content", mt: 0.5 }}
                />
              </Tooltip>
            ))}
          </Box>
        );
      },
    },
    {
      field: "instrument",
      headerName: "Instrument",
      minWidth: 110,
      hideable: false,
      sortable: false,
      valueGetter: (_value: any, row: any) => row.allocation?.instrument?.name,
      renderCell: ({ row, value }: any) => (
        <Link to={`/instrument/${row.allocation?.instrument_id}`}>{value}</Link>
      ),
    },
    statusColumn,
    requestedColumn,
    { ...requesterColumn, sortable: false },
    { ...groupColumn, sortable: false },
    { ...allocationColumn, sortable: false },
    {
      field: "priority",
      headerName: "Priority",
      minWidth: 80,
      sortable: false,
      valueGetter: (_value: any, row: any) => row.payload?.priority,
    },
    {
      field: "payload",
      headerName: "Payload",
      flex: 2,
      minWidth: 160,
      sortable: false,
      valueGetter: (_value: any, row: any) => {
        const { priority, ...payload } = row.payload ?? {};
        return payload;
      },
      renderCell: ({ value }: any) => <JsonCell data={value} />,
    },
    transactionsColumn,
    actionsColumn("actions", "Follow and delete", 90, (row: any) =>
      renderActions(row, "delete"),
    ),
  ];

  return (
    <Box data-testid="followup-requests-table">
      <StyledDataGrid
        height="auto"
        density="compact"
        getRowHeight={() => "auto"}
        sx={matchingTableSx}
        rows={requests}
        columns={columns}
        loading={loading}
        localeText={{ noRowsLabel: "No follow-up requests found." }}
        paginationMode="server"
        rowCount={totalMatches}
        paginationModel={paginationModel}
        onPaginationModelChange={onPaginationModelChange}
        sortingMode="server"
        sortModel={sortModel}
        onSortModelChange={onSortModelChange}
        disableColumnFilter
        initialState={{
          columns: { columnVisibilityModel: { Transactions: false } },
        }}
        slots={{ toolbar: FollowupRequestTableToolbar }}
        slotProps={{
          toolbar: {
            onDownload: () => downloadRequestsCsv(onDownload),
            onSchedule: () => setDialog("schedule"),
            onPrioritize: () => setDialog("prioritize"),
            clashCount: shownClashCount,
          },
        }}
        showToolbar
      />
      {requestToEdit && (
        <EditFollowupRequestDialog
          followupRequest={requestToEdit}
          instrumentFormParams={instrumentFormParams}
          onClose={() => setRequestIdToEdit(null)}
          requestType={requestTypeOf(requestToEdit)}
          refresh
        />
      )}
      <FollowupScheduleDialog
        open={dialog === "schedule"}
        onClose={() => setDialog(null)}
      />
      <FollowupPrioritizationDialog
        open={dialog === "prioritize"}
        onClose={() => setDialog(null)}
        followupRequests={requests}
      />
    </Box>
  );
};

export default FollowupRequestTable;
