import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";

import { useGetAllocationsApiObsplanQuery } from "../../ducks/allocations";
import { useGetDefaultObservationPlansQuery } from "../../ducks/default_observation_plans";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { useGetAllObservationPlanRequestsQuery } from "../../ducks/observationPlans";
import { useGetProfileQuery } from "../../ducks/profile";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import { instrumentLabel } from "../../utils/format";
import Paper from "../Paper";
import {
  type DateRange,
  StatusHeader,
  TimeWindowControl,
  windowMs,
} from "../StatusSummary";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import {
  durationColumn,
  requestedColumn,
  statusColumn,
} from "../followup_request/columns";
import RequestStatusTiles from "../followup_request/RequestStatusTiles";
import { matchingTableSx } from "../source/AssociatedObjs";
import DefaultObservationPlanTable from "./DefaultObservationPlanTable";

interface Filters extends DateRange {
  windowKey: string;
  instrumentID?: number | undefined;
  status?: string | undefined;
  statusReason?: string | undefined;
}

const columns: any[] = [
  { field: "id", headerName: "ID", width: 80, sortable: false },
  {
    field: "dateobs",
    headerName: "Event",
    flex: 1,
    minWidth: 170,
    sortable: false,
    renderCell: ({ value }: any) => (
      <Link to={`/gcn_events/${value}`}>{value}</Link>
    ),
  },
  {
    field: "localization_name",
    headerName: "Skymap",
    flex: 1,
    minWidth: 200,
    sortable: false,
  },
  {
    field: "instrument_name",
    headerName: "Instrument",
    minWidth: 110,
    sortable: false,
    renderCell: ({ row, value }: any) => (
      <Link to={`/instrument/${row.allocation?.instrument_id}`}>{value}</Link>
    ),
  },
  {
    field: "scheduler",
    headerName: "Scheduler",
    minWidth: 110,
    sortable: false,
    valueGetter: (_value: any, row: any) => row.payload?.scheduler || "gwemopt",
  },
  statusColumn,
  requestedColumn,
  durationColumn,
];

const ObservationPlanRequestsToolbar = () => (
  <DataGridToolbar title="Observation Plan Requests" showQuickFilter={false} />
);

const ObservationPlanRequestList = () => {
  const [now] = useState(() => Date.now());
  const [filters, setFilters] = useState<Filters>({ windowKey: "1w" });
  const [paginationModel, setPaginationModel] = useState({
    page: 0,
    pageSize: 25,
  });
  const [sortModel, setSortModel] = useState<any[]>([
    { field: "created_at", sort: "desc" },
  ]);
  const { data: allocations = [] } = useGetAllocationsApiObsplanQuery();
  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: telescopeList = [] } = useGetTelescopesQuery();

  const instruments = instrumentList
    .filter(({ id }: any) =>
      allocations.some(({ instrument_id }: any) => instrument_id === id),
    )
    .map((instrument: any) => ({
      ...instrument,
      label: instrumentLabel(instrument, telescopeList),
    }))
    .sort((a: any, b: any) => a.label.localeCompare(b.label));

  const { windowKey, startDate, endDate, status, statusReason, instrumentID } =
    filters;
  const ms = windowMs(windowKey);
  const countParams = {
    instrumentID,
    ...(windowKey === "custom"
      ? { startDate, endDate }
      : ms !== Infinity && { startDate: new Date(now - ms).toISOString() }),
  };
  const { data: countData } = useGetAllObservationPlanRequestsQuery({
    ...countParams,
    statusCounts: true,
  });
  const { data, isFetching } = useGetAllObservationPlanRequestsQuery({
    ...countParams,
    status,
    statusReason,
    pageNumber: paginationModel.page + 1,
    numPerPage: paginationModel.pageSize,
    sortBy: sortModel[0]?.field ?? "created_at",
    sortOrder: sortModel[0]?.sort ?? "desc",
  });

  const onFiltersChange = useCallback((changes: Partial<Filters>) => {
    setFilters((previous) => ({
      ...previous,
      ...("status" in changes && { statusReason: undefined }),
      ...changes,
    }));
    setPaginationModel((previous) => ({ ...previous, page: 0 }));
  }, []);

  return (
    <>
      <Paper sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <StatusHeader title="Observation plan health">
          <TimeWindowControl
            value={windowKey}
            onChange={(value) => onFiltersChange({ windowKey: value })}
            customRange={{ startDate, endDate, onChange: onFiltersChange }}
          />
        </StatusHeader>
        <RequestStatusTiles
          statusCounts={(countData as any)?.statusCounts}
          status={status}
          statusReason={statusReason}
          onChange={onFiltersChange}
          emptyLabel="No observation plan requests match this window and these filters."
        />
        <Autocomplete
          size="small"
          options={instruments}
          value={instruments.find(({ id }: any) => id === instrumentID) ?? null}
          onChange={(_e, instrument) =>
            onFiltersChange({ instrumentID: instrument?.id })
          }
          renderInput={(params) => <TextField {...params} label="Instrument" />}
          sx={{ maxWidth: 360 }}
        />
      </Paper>
      <StyledDataGrid
        height="auto"
        density="compact"
        sx={matchingTableSx}
        rows={data?.requests ?? []}
        columns={columns}
        loading={isFetching}
        localeText={{ noRowsLabel: "No observation plan requests found." }}
        paginationMode="server"
        rowCount={data?.totalMatches ?? 0}
        paginationModel={paginationModel}
        onPaginationModelChange={setPaginationModel}
        sortingMode="server"
        sortModel={sortModel}
        onSortModelChange={(model: any[]) => {
          setSortModel(model);
          setPaginationModel({ ...paginationModel, page: 0 });
        }}
        disableColumnFilter
        slots={{ toolbar: ObservationPlanRequestsToolbar }}
        showToolbar
      />
    </>
  );
};

const ObservationPlanRequestPage = () => {
  const [tabIndex, setTabIndex] = useState(0);
  const { data: defaultObservationPlanList = [], isLoading } =
    useGetDefaultObservationPlansQuery();
  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: currentUser } = useGetProfileQuery();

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
      {tabIndex === 0 && <ObservationPlanRequestList />}
      {tabIndex === 1 && (
        <DefaultObservationPlanTable
          default_observation_plans={defaultObservationPlanList}
          instruments={instrumentList}
          telescopes={telescopeList}
          loading={isLoading}
          managePermission={
            currentUser?.permissions?.includes("System admin") ||
            currentUser?.permissions?.includes("Manage observation plans") ||
            false
          }
        />
      )}
    </Box>
  );
};

export default ObservationPlanRequestPage;
