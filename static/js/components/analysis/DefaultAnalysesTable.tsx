import { useState } from "react";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import DeleteIcon from "@mui/icons-material/Delete";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetAnalysisServicesQuery } from "../../ducks/analysis_services";
import {
  useDeleteDefaultAnalysisMutation,
  useGetAllDefaultAnalysesQuery,
} from "../../ducks/default_analyses";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetProfileQuery } from "../../ducks/profile";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import { triggerLabels } from "./DefaultAnalysisList";

dayjs.extend(relativeTime);
dayjs.extend(utc);

// stats.last_run is naive UTC. A rule that never ran keeps its creation time
// there with a count of 0, and the count only resets on the next run.
const lastRunOf = (stats: any) =>
  stats?.last_run && stats.daily_count > 0 ? dayjs.utc(stats.last_run) : null;

const runsTodayOf = (stats: any) => {
  const lastRun = lastRunOf(stats);
  return lastRun?.isSame(dayjs.utc(), "day") ? stats.daily_count : 0;
};

const UsageCell = ({ stats }: { stats: any }) => {
  const count = runsTodayOf(stats);
  const limit = stats?.daily_limit;
  if (!limit) return null;
  return (
    <Box sx={{ width: "100%" }}>
      <Typography variant="caption">
        {count} / {limit}
      </Typography>
      <LinearProgress
        variant="determinate"
        value={Math.min(100, (100 * count) / limit)}
        color={count >= limit ? "error" : "primary"}
        aria-label={`${count} of ${limit} runs today`}
      />
    </Box>
  );
};

const DefaultAnalysesToolbar = () => (
  <DataGridToolbar title="Default Analyses" />
);

const DefaultAnalysesTable = () => {
  const dispatch = useAppDispatch();
  const { data: defaultAnalyses, isLoading } = useGetAllDefaultAnalysesQuery();
  const { data: analysisServices } = useGetAnalysisServicesQuery();
  const groups = useGetGroupsQuery().data?.all ?? [];
  const { data: currentUser } = useGetProfileQuery();
  const [deleteDefaultAnalysis] = useDeleteDefaultAnalysisMutation();
  const [toDelete, setToDelete] = useState<any>(null);

  const deletePermission =
    currentUser?.permissions?.includes("System admin") ||
    currentUser?.permissions?.includes("Manage Analysis Services") ||
    false;

  const serviceName = (id: number) => {
    const service = ((analysisServices as any[]) || []).find(
      (s) => s.id === id,
    );
    return service?.display_name || service?.name || `Service ${id}`;
  };
  const groupName = (id: number) =>
    groups.find((g: any) => g.id === id)?.name ?? `group ${id}`;

  const doDelete = () => {
    deleteDefaultAnalysis({
      analysisServiceId: toDelete.analysis_service_id,
      defaultAnalysisId: toDelete.id,
    })
      .unwrap()
      .then(() => {
        dispatch(showNotification("Default analysis deleted"));
        setToDelete(null);
      })
      .catch(() => {});
  };

  const columns: any[] = [
    {
      field: "service",
      headerName: "Service",
      flex: 1,
      minWidth: 160,
      valueGetter: (_value: any, row: any) =>
        serviceName(row.analysis_service_id),
    },
    {
      field: "trigger",
      headerName: "Trigger",
      flex: 2,
      minWidth: 240,
      valueGetter: (_value: any, row: any) =>
        triggerLabels(row.source_filter, groupName).join(", "),
      renderCell: ({ row }: any) => (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, py: 0.5 }}>
          {triggerLabels(row.source_filter, groupName).map((label) => (
            <Chip key={label} size="small" variant="outlined" label={label} />
          ))}
        </Box>
      ),
    },
    {
      field: "groups",
      headerName: "Groups",
      flex: 1,
      minWidth: 140,
      valueGetter: (_value: any, row: any) =>
        (row.groups || []).map((g: any) => g.name).join(", "),
    },
    {
      field: "today",
      headerName: "Runs today",
      minWidth: 120,
      valueGetter: (_value: any, row: any) => runsTodayOf(row.stats),
      renderCell: ({ row }: any) => <UsageCell stats={row.stats} />,
    },
    {
      field: "last_run",
      headerName: "Last run",
      minWidth: 130,
      valueGetter: (_value: any, row: any) =>
        lastRunOf(row.stats)?.valueOf() ?? null,
      renderCell: ({ row }: any) => {
        const lastRun = lastRunOf(row.stats);
        return lastRun ? (
          <Tooltip title={`${lastRun.format("YYYY-MM-DD HH:mm")} UTC`}>
            <span>{lastRun.fromNow()}</span>
          </Tooltip>
        ) : (
          <Typography variant="body2" color="text.secondary">
            Never
          </Typography>
        );
      },
    },
    {
      field: "author",
      headerName: "Created by",
      minWidth: 120,
      valueGetter: (_value: any, row: any) => row.author?.username,
    },
    ...(deletePermission
      ? [
          {
            field: "delete",
            headerName: " ",
            width: 60,
            sortable: false,
            filterable: false,
            renderCell: ({ row }: any) => (
              <IconButton
                size="small"
                color="error"
                aria-label="Delete default analysis"
                onClick={() => setToDelete(row)}
                data-testid={`delete-default-analysis-${row.id}`}
              >
                <DeleteIcon fontSize="small" />
              </IconButton>
            ),
          },
        ]
      : []),
  ];

  return (
    <>
      <StyledDataGrid
        autoHeight
        getRowHeight={() => "auto"}
        loading={isLoading}
        rows={(defaultAnalyses as any[]) || []}
        columns={columns}
        localeText={{
          noRowsLabel:
            "No default analyses. Add one from an analysis service's page.",
        }}
        showToolbar
        slots={{ toolbar: DefaultAnalysesToolbar }}
        initialState={{
          sorting: { sortModel: [{ field: "service", sort: "asc" }] },
        }}
      />
      <ConfirmDeletionDialog
        deleteFunction={doDelete}
        dialogOpen={toDelete !== null}
        closeDialog={() => setToDelete(null)}
        resourceName="default analysis"
      />
    </>
  );
};

export default DefaultAnalysesTable;
