import { useState } from "react";
import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import JsonCell from "../JsonCell";
import EditFollowupRequestDialog from "./EditFollowupRequestDialog";
import FollowupRequestActions from "./FollowupRequestActions";
import WatcherButton from "./WatcherButton";
import {
  MATCHING_ROW_CLASS,
  MatchingSourceLink,
  MatchingSourcesToggle,
  matchingTableSx,
} from "../source/AssociatedObjs";
import {
  actionsColumn,
  allocationColumn,
  groupColumn,
  purposeColumn,
  requestedColumn,
  requesterColumn,
  statusColumn,
  transactionsColumn,
} from "./columns";

const isObject = (value: any) => value !== null && typeof value === "object";

const dataUrlName = (value: any) =>
  typeof value === "string" && value.startsWith("data:")
    ? decodeURIComponent(value.match(/;name=([^;]*);/)?.[1] ?? "file")
    : null;

const DISPLAYED_COLUMNS = [
  "requester",
  "allocation",
  "start_date",
  "end_date",
  "mode",
  "request",
  "filter",
  "filters",
  "field_ids",
  "priority",
  "status",
  "modify",
  "watch",
];

const KEY_RANK: Record<string, number> = {
  start_date: 0,
  end_date: 1,
  observation_type: 2,
  priority: 4,
  status: 5,
};

const keyOrder = (a: string, b: string) =>
  (KEY_RANK[a] ?? 3) - (KEY_RANK[b] ?? 3) || (a < b ? -1 : Number(a > b));

const FollowupRequestListToolbar = ({
  matching,
}: {
  matching?: { shown: boolean; onChange: (shown: boolean) => void };
}) => (
  <DataGridToolbar showExport={false} showExpandAll>
    {matching && <MatchingSourcesToggle {...matching} />}
  </DataGridToolbar>
);

interface FollowupRequestListsProps {
  followupRequests: any[];
  associatedRequests?: any[];
  instrumentList: any[];
  instrumentFormParams: any;
  requestType?: string;
  showEmptyMessage?: boolean;
}

const FollowupRequestLists = ({
  followupRequests,
  associatedRequests = [],
  instrumentList,
  instrumentFormParams,
  requestType = "triggered",
  showEmptyMessage = true,
}: FollowupRequestListsProps) => {
  // Not in the cell: its DataGrid column is virtualized, a remount would close the dialog.
  const [requestIdToEdit, setRequestIdToEdit] = useState<number | null>(null);
  const [showMatching, setShowMatching] = useState(true);
  const [columnVisibilityModel, setColumnVisibilityModel] = useState<Record<
    string,
    boolean
  > | null>(null);

  const [schema, otherSchema] =
    requestType === "triggered"
      ? ["formSchema", "formSchemaForcedPhotometry"]
      : ["formSchemaForcedPhotometry", "formSchema"];
  const instruments = instrumentList.filter(
    (inst) => instrumentFormParams[inst.id]?.[schema] != null,
  );
  const ofType = (request: any) =>
    request?.payload?.request_type === requestType ||
    (request?.allocation?.instrument_id in instrumentFormParams &&
      instrumentFormParams[request.allocation.instrument_id]?.[otherSchema] ==
        null);
  const requests = followupRequests.filter(ofType);
  const associated = associatedRequests.filter(ofType);
  const associatedIds = new Set(associated.map((request) => request.id));

  if (!(requests.length + associated.length) || !instruments.length) {
    return showEmptyMessage ? (
      <Typography variant="body2" sx={{ color: "text.secondary" }}>
        No follow-up requests found.
      </Typography>
    ) : null;
  }

  const instLookUp = Object.fromEntries(
    instruments.map((inst: any) => [inst.id, inst]),
  );
  const rows = [...requests, ...(showMatching ? associated : [])].sort(
    (a, b) => (a.created_at < b.created_at ? 1 : -1),
  );
  const instrumentIds = [
    ...new Set<number>(rows.map((row) => row.allocation.instrument_id)),
  ];
  const keys = [
    ...new Set<string>(rows.flatMap((row) => Object.keys(row.payload))),
  ]
    .filter((key) => !(requestType === "triggered" && key === "purpose"))
    .sort(keyOrder);
  const formParamsList = instrumentIds
    .map((id) => instrumentFormParams[id])
    .filter(Boolean);

  const defaultVisibility: Record<string, boolean> = { Transactions: false };
  const renderActions = (
    row: any,
    actions: "delete" | "update",
    withWatcher: boolean,
  ) => {
    if (associatedIds.has(row.id)) {
      return actions === "update" ? (
        <MatchingSourceLink objId={row.obj_id} survey={row.survey} />
      ) : null;
    }
    const instrumentParams = instrumentFormParams[row.allocation.instrument_id];
    const methodsImplemented = instrumentParams?.methodsImplemented ?? {};
    return (
      <>
        {withWatcher && <WatcherButton followupRequest={row} />}
        <FollowupRequestActions
          request={row}
          methodsImplemented={methodsImplemented}
          editable={!!methodsImplemented.update && requestType === "triggered"}
          canTagPurpose={
            requestType === "triggered" &&
            instrumentParams?.formSchema?.properties?.purpose == null
          }
          manualStatus={!!instrumentParams?.manualStatus}
          refresh={false}
          onEdit={setRequestIdToEdit}
          actions={actions}
        />
      </>
    );
  };

  const columns: any[] = [
    actionsColumn("update", "Edit", 120, (row: any) =>
      renderActions(row, "update", false),
    ),
    {
      field: "instrument",
      headerName: "Instrument",
      minWidth: 110,
      hideable: false,
      valueGetter: (_value: any, row: any) =>
        instLookUp[row.allocation.instrument_id]?.name ??
        row.allocation.instrument?.name,
      renderCell: ({ row, value }: any) => (
        <Link to={`/instrument/${row.allocation.instrument_id}`}>{value}</Link>
      ),
    },
    statusColumn,
    ...(requestType === "triggered" ? [purposeColumn] : []),
    requestedColumn,
    requesterColumn,
    groupColumn,
    allocationColumn,
  ];

  if (
    formParamsList.some((params) => params.formSchema?.properties?.station_name)
  ) {
    columns.push({
      field: "station",
      headerName: "Station",
      flex: 1,
      minWidth: 120,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => row?.payload?.station_name,
    });
  }

  keys.forEach((key) => {
    const headerName =
      formParamsList.map((params) => params.aliasLookup?.[key]).find(Boolean) ??
      key;
    const field = `payload.${key}`;
    columns.push({
      field,
      headerName,
      flex: 1,
      minWidth: 120,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => {
        const value = row.payload?.[key];
        return Array.isArray(value) && !value.some(isObject)
          ? value.join(",")
          : value;
      },
      renderCell: ({ value }: any) => {
        if (isObject(value)) return <JsonCell data={value} />;
        const fileName = dataUrlName(value);
        return fileName ? (
          <a href={value} download={fileName}>
            {fileName}
          </a>
        ) : (
          String(value ?? "")
        );
      },
    });
    if (!DISPLAYED_COLUMNS.includes(headerName.toLowerCase())) {
      defaultVisibility[field] = false;
    }
  });

  columns.push(
    transactionsColumn,
    actionsColumn("actions", "Follow and delete", 90, (row: any) =>
      renderActions(row, "delete", true),
    ),
  );

  const requestToEdit = requests.find(
    (request: any) => request.id === requestIdToEdit,
  );

  return (
    <Box
      data-testid={instrumentIds
        .map((id) => `${id}_followupRequestsTable`)
        .join(" ")}
    >
      {requestToEdit && (
        <EditFollowupRequestDialog
          followupRequest={requestToEdit}
          instrumentFormParams={instrumentFormParams}
          onClose={() => setRequestIdToEdit(null)}
          requestType={requestType}
        />
      )}
      <StyledDataGrid
        height="auto"
        density="compact"
        getRowHeight={() => "auto"}
        getRowClassName={({ row }: any) =>
          associatedIds.has(row.id) ? MATCHING_ROW_CLASS : ""
        }
        sx={matchingTableSx}
        rows={rows}
        columns={columns}
        columnVisibilityModel={columnVisibilityModel ?? defaultVisibility}
        onColumnVisibilityModelChange={setColumnVisibilityModel}
        initialState={{ pagination: { paginationModel: { pageSize: 5 } } }}
        pageSizeOptions={[5, 10, 25]}
        hideFooter={rows.length <= 5}
        slots={{ toolbar: FollowupRequestListToolbar }}
        slotProps={{
          toolbar: associated.length
            ? { matching: { shown: showMatching, onChange: setShowMatching } }
            : {},
        }}
        showToolbar
      />
    </Box>
  );
};

export default FollowupRequestLists;
