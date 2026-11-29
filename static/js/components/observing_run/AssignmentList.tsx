import { useState } from "react";
import { Link } from "react-router-dom";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import DeleteOutlinedIcon from "@mui/icons-material/DeleteOutlined";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Typography from "@mui/material/Typography";
import dayjs from "dayjs";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import ModifyAssignment from "./ModifyAssignment";
import { ASSIGNMENT_PURPOSES } from "./AssignmentForm";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import {
  MATCHING_ROW_CLASS,
  MatchingSourceLink,
  MatchingSourcesToggle,
  matchingTableSx,
} from "../source/AssociatedObjs";
import { statusColor } from "../followup_request/status";
import {
  useDeleteAssignmentMutation,
  useEditAssignmentMutation,
} from "../../ducks/source";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import Box from "@mui/material/Box";

const ASSIGNMENT_STATUSES = ["pending", "complete", "not observed"];

const StatusChip = ({
  status,
  onChange,
  testId,
}: {
  status: string;
  onChange?: (status: string) => void;
  testId?: string;
}) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const chip = (
    <Chip
      size="small"
      variant="outlined"
      label={status}
      color={statusColor(status)}
      data-testid={testId}
      {...(onChange && { onClick: (e: any) => setAnchor(e.currentTarget) })}
    />
  );
  if (!onChange) return chip;
  return (
    <>
      <Tooltip title="Change status" disableFocusListener>
        {chip}
      </Tooltip>
      <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)}>
        {[...new Set([...ASSIGNMENT_STATUSES, status])].map((option) => (
          <MenuItem
            key={option}
            dense
            selected={option === status}
            onClick={() => {
              setAnchor(null);
              if (option !== status) onChange(option);
            }}
          >
            {option}
          </MenuItem>
        ))}
      </Menu>
    </>
  );
};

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

  const iconColumn = (field: string, render: (row: any) => any) => ({
    field,
    headerName: "",
    renderHeader: () => null,
    width: 56,
    hideable: false,
    sortable: false,
    filterable: false,
    disableColumnMenu: true,
    renderCell: ({ row }: any) => (
      <Box sx={{ display: "flex", alignItems: "center", height: "100%" }}>
        {render(row)}
      </Box>
    ),
  });

  const columns: any[] = [
    iconColumn("edit", (row) =>
      associatedIds.has(row.id) ? (
        <MatchingSourceLink objId={row.obj_id} survey={row.survey} />
      ) : (
        <Tooltip title="Edit">
          <IconButton
            size="small"
            color="primary"
            onClick={() => openEditDialog(row.id)}
          >
            <EditOutlinedIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      ),
    ),
    {
      field: "instrument",
      headerName: "Instrument",
      flex: 1,
      minWidth: 100,
      hideable: false,
      sortable: false,
      valueGetter: (_value: any, row: any) =>
        instrumentList?.find((i: any) => i.id === row.run?.instrument_id)
          ?.name || "",
      renderCell: ({ row, value }: any) => (
        <Link to={`/instrument/${row.run?.instrument_id}`}>{value}</Link>
      ),
    },
    {
      field: "runDate",
      headerName: "Run date",
      flex: 1,
      minWidth: 110,
      hideable: false,
      sortable: false,
      valueGetter: (_value: any, row: any) => row.run?.calendar_date || "",
      renderCell: ({ row, value }: any) => (
        <Link to={`/run/${row.run_id}`}>{value}</Link>
      ),
    },
    {
      field: "status",
      headerName: "Status",
      flex: 1,
      minWidth: 130,
      hideable: false,
      sortable: false,
      renderCell: ({ row, value }: any) => (
        <StatusChip
          status={value}
          testId={`assignmentStatus_${row.id}`}
          {...(!associatedIds.has(row.id) && {
            onChange: (status: string) => updateStatus(row.id, status),
          })}
        />
      ),
    },
    {
      field: "priority",
      headerName: "Priority",
      flex: 1,
      minWidth: 80,
      sortable: false,
    },
    {
      field: "purpose",
      headerName: "Purpose",
      flex: 1,
      minWidth: 110,
      sortable: false,
      type: "singleSelect",
      valueOptions: ASSIGNMENT_PURPOSES,
    },
    {
      field: "requester",
      headerName: "Requester",
      flex: 1,
      minWidth: 110,
      sortable: false,
      valueGetter: (_value: any, row: any) => row.requester?.username || "",
      renderCell: ({ row, value }: any) => (
        <Link to={`/user/${row.requester?.id}`}>{value}</Link>
      ),
    },
    {
      field: "comment",
      headerName: "Comment",
      flex: 2,
      minWidth: 140,
      sortable: false,
    },
    {
      field: "pi",
      headerName: "PI",
      flex: 1,
      minWidth: 120,
      sortable: false,
      valueGetter: (_value: any, row: any) => row.run?.pi || "",
    },
    {
      field: "run_id",
      headerName: "Run ID",
      minWidth: 80,
      sortable: false,
    },
    iconColumn("delete", (row) =>
      associatedIds.has(row.id) ? null : (
        <Tooltip title="Delete">
          <IconButton
            size="small"
            color="error"
            id={`delete_button_assignment_${row.id}`}
            onClick={() => openDeleteDialog(row.id)}
          >
            <DeleteOutlinedIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      ),
    ),
  ];

  return (
    <div>
      <StyledDataGrid
        height="auto"
        density="compact"
        getRowHeight={() => "auto"}
        rows={rows}
        columns={columns}
        getRowClassName={({ row }: any) =>
          associatedIds.has(row.id) ? MATCHING_ROW_CLASS : ""
        }
        sx={matchingTableSx}
        getRowId={(row: any) => row.id}
        initialState={{
          columns: { columnVisibilityModel: { pi: false, run_id: false } },
          pagination: { paginationModel: { pageSize: 5 } },
        }}
        pageSizeOptions={[5, 10, 25]}
        hideFooter={rows.length <= 5}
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
