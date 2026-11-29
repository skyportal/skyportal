import { useState } from "react";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import DeleteOutlinedIcon from "@mui/icons-material/DeleteOutlined";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Typography from "@mui/material/Typography";
import dayjs from "dayjs";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import ModifyAssignment from "./ModifyAssignment";
import { ASSIGNMENT_PURPOSES } from "./AssignmentForm";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import {
  MatchingSourceHelp,
  MatchingSourcesToggle,
} from "../source/AssociatedObjs";
import {
  useDeleteAssignmentMutation,
  useEditAssignmentMutation,
} from "../../ducks/source";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import Box from "@mui/material/Box";
import { alpha } from "@mui/material/styles";

const ASSIGNMENT_STATUSES = ["pending", "complete", "not observed"];

const AssignmentListToolbar = ({
  matching,
}: {
  matching?: { shown: boolean; onChange: (shown: boolean) => void };
}) => (
  <DataGridToolbar>
    {matching && <MatchingSourcesToggle {...matching} />}
  </DataGridToolbar>
);

interface AssignmentListProps {
  assignments: any[];
  associatedAssignments?: any[];
  showEmptyMessage?: boolean;
}

const AssignmentList = ({
  assignments,
  associatedAssignments = [],
  showEmptyMessage = true,
}: AssignmentListProps) => {
  const dispatch = useAppDispatch();
  const [deleteAssignmentMutation] = useDeleteAssignmentMutation();
  const [editAssignment] = useEditAssignmentMutation();

  const [editDialogOpen, setEditDialogOpen] = useState(false);
  const [showMatching, setShowMatching] = useState(true);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [assignmentToEditDelete, setAssignmentToEditDelete] =
    useState<any>(null);

  const { data: instrumentList = [] } = useGetInstrumentsQuery() as {
    data: any[];
  };

  const openEditDialog = (id: any) => {
    setEditDialogOpen(true);
    setAssignmentToEditDelete(id);
  };
  const closeEditDialog = () => {
    setEditDialogOpen(false);
    setAssignmentToEditDelete(null);
  };

  const openDeleteDialog = (id: any) => {
    setDeleteDialogOpen(true);
    setAssignmentToEditDelete(id);
  };
  const closeDeleteDialog = () => {
    setDeleteDialogOpen(false);
    setAssignmentToEditDelete(null);
  };

  const updateStatus = (assignmentID: number, status: string) => {
    editAssignment({ params: { status }, assignmentID })
      .unwrap()
      .then(() => {
        dispatch(showNotification(`Assignment marked ${status}`));
      })
      .catch(() => {});
  };

  const deleteAssignment = () => {
    deleteAssignmentMutation(assignmentToEditDelete)
      .unwrap()
      .then(() => {
        dispatch(showNotification("Unassigned target from observing run"));
        closeDeleteDialog();
      })
      .catch(() => {
        // error notification handled by the baseQuery
      });
  };

  const associatedIds = new Set(associatedAssignments.map((a) => a.id));

  if (assignments.length + associatedAssignments.length === 0) {
    return showEmptyMessage ? (
      <Typography variant="body2" sx={{ color: "text.secondary" }}>
        No assignments yet
      </Typography>
    ) : null;
  }

  // `assignments` is frozen RTK Query data, so copy before sorting in place.
  const rows = [
    ...assignments,
    ...(showMatching ? associatedAssignments : []),
  ].sort((a, b) =>
    a.run?.calendar_date && b.run?.calendar_date
      ? dayjs(a.run.calendar_date).unix() - dayjs(b.run.calendar_date).unix()
      : 0,
  );

  const runForRow = (row: any) => row.run;

  const columns: any[] = [
    {
      field: "run_id",
      headerName: "Run Id",
      flex: 1,
      minWidth: 90,
      sortable: false,
      renderCell: (params: any) => (
        <a href={`/run/${params.value}`}>{params.value}</a>
      ),
    },
    {
      field: "requester",
      headerName: "Requester",
      flex: 1,
      minWidth: 120,
      sortable: false,
      valueGetter: (_value: any, row: any) => row.requester?.username || "",
    },
    {
      field: "instrument",
      headerName: "Instrument",
      flex: 1,
      minWidth: 120,
      sortable: false,
      valueGetter: (_value: any, row: any) => {
        const run = runForRow(row);
        const instrument = instrumentList?.filter(
          (i: any) => i.id === run?.["instrument_id"],
        )[0];
        return instrument?.name || "Loading...";
      },
    },
    {
      field: "runDate",
      headerName: "Run Date",
      flex: 1,
      minWidth: 120,
      sortable: false,
      valueGetter: (_value: any, row: any) =>
        runForRow(row)?.["calendar_date"] || "Loading...",
    },
    {
      field: "pi",
      headerName: "PI",
      flex: 1,
      minWidth: 120,
      sortable: false,
      valueGetter: (_value: any, row: any) =>
        runForRow(row)?.["pi"] || "Loading...",
    },
    {
      field: "priority",
      headerName: "Priority",
      flex: 1,
      minWidth: 90,
      sortable: false,
    },
    {
      field: "purpose",
      headerName: "Purpose",
      flex: 1,
      minWidth: 120,
      sortable: false,
      type: "singleSelect",
      valueOptions: ASSIGNMENT_PURPOSES,
    },
    {
      field: "status",
      headerName: "Status",
      flex: 1,
      minWidth: 140,
      sortable: false,
      renderCell: (params: any) =>
        associatedIds.has(params.row.id) ? (
          params.value
        ) : (
          <Select
            variant="standard"
            disableUnderline
            size="small"
            sx={{ fontSize: "0.875rem" }}
            value={params.value}
            onChange={(event) =>
              updateStatus(params.row.id, event.target.value)
            }
            data-testid={`assignmentStatusSelect_${params.row.id}`}
          >
            {[...new Set([...ASSIGNMENT_STATUSES, params.value])].map(
              (status) => (
                <MenuItem key={status} value={status}>
                  {status}
                </MenuItem>
              ),
            )}
          </Select>
        ),
    },
    {
      field: "comment",
      headerName: "Comment",
      flex: 1,
      minWidth: 140,
      sortable: false,
    },
    {
      field: "manage",
      headerName: " ",
      width: 100,
      sortable: false,
      filterable: false,
      renderCell: (params: any) => {
        const assignment = params.row;
        if (associatedIds.has(assignment.id)) {
          return (
            <Box
              sx={{
                display: "flex",
                justifyContent: "flex-end",
                width: "100%",
              }}
            >
              <MatchingSourceHelp
                objId={assignment.obj_id}
                survey={assignment.survey}
              />
            </Box>
          );
        }
        return (
          <Box
            sx={{
              display: "flex",
              flexDirection: "row",
              justifyContent: "flex-end",
              alignItems: "center",
            }}
          >
            <Tooltip title="Edit">
              <IconButton
                size="small"
                color="primary"
                onClick={() => openEditDialog(assignment.id)}
              >
                <EditOutlinedIcon fontSize="small" />
              </IconButton>
            </Tooltip>
            <Tooltip title="Delete">
              <IconButton
                size="small"
                color="error"
                id={`delete_button_assignment_${assignment.id}`}
                onClick={() => openDeleteDialog(assignment.id)}
              >
                <DeleteOutlinedIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          </Box>
        );
      },
    },
  ];

  return (
    <div>
      <StyledDataGrid
        autoHeight
        rows={rows}
        columns={columns}
        getRowClassName={({ row }: any) =>
          associatedIds.has(row.id) ? "associated-assignment" : ""
        }
        sx={(theme: any) => ({
          "& .associated-assignment": {
            backgroundColor: alpha(theme.palette.warning.main, 0.08),
            "&:hover": {
              backgroundColor: alpha(theme.palette.warning.main, 0.14),
            },
          },
        })}
        getRowId={(row: any) => row.id}
        slots={{ toolbar: AssignmentListToolbar }}
        slotProps={{
          toolbar: associatedAssignments.length
            ? { matching: { shown: showMatching, onChange: setShowMatching } }
            : {},
        }}
        showToolbar
      />
      <Dialog
        open={editDialogOpen && assignmentToEditDelete !== null}
        onClose={closeEditDialog}
        maxWidth="md"
      >
        <DialogTitle>Edit Assignment</DialogTitle>
        <DialogContent dividers>
          {assignments.some((a) => a.id === assignmentToEditDelete) && (
            <ModifyAssignment
              assignment={assignments.find(
                (a) => a.id === assignmentToEditDelete,
              )}
              onClose={closeEditDialog}
            />
          )}
        </DialogContent>
      </Dialog>
      <ConfirmDeletionDialog
        deleteFunction={deleteAssignment}
        dialogOpen={deleteDialogOpen}
        closeDialog={closeDeleteDialog}
        resourceName="assignment"
      />
    </div>
  );
};

export default AssignmentList;
