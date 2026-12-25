import { useState } from "react";

import { makeStyles } from "tss-react/mui";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import OpenInFullIcon from "@mui/icons-material/OpenInFull";
import CloseIcon from "@mui/icons-material/Close";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import Typography from "@mui/material/Typography";

import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const useStyles = makeStyles()(() => ({
  container: {
    display: "flex",
    flexDirection: "column",
    flex: 1,
    minHeight: 0,
    height: "100%",
    width: "100%",
  },
  dialogContent: {
    padding: 0,
  },
}));

const renderStatus = (params: any) => {
  const status = params.row.status || "not vetted";
  return (
    <Chip
      size="small"
      variant="outlined"
      label={status}
      color={
        (
          {
            highlighted: "success",
            rejected: "error",
            ambiguous: "primary",
            pending: "warning",
          } as Record<string, any>
        )[status] ?? "default"
      }
    />
  );
};

const columns: any[] = [
  { field: "dateobs", headerName: "GCN Event", flex: 1, minWidth: 160 },
  {
    field: "status",
    headerName: "Status",
    width: 120,
    sortable: false,
    display: "flex",
    renderCell: renderStatus,
  },
  { field: "explanation", headerName: "Explanation", flex: 1, minWidth: 160 },
  { field: "notes", headerName: "Notes", flex: 1, minWidth: 160 },
];

interface GcnNotesToolbarProps {
  title: string;
  open: boolean;
  onToggle: () => void;
  onExpand?: () => void;
}

const GcnNotesToolbar = ({
  title,
  open,
  onToggle,
  onExpand,
}: GcnNotesToolbarProps) => (
  <DataGridToolbar
    title={title}
    open={open}
    onToggle={onToggle}
    showQuickFilter={false}
  >
    {onExpand && (
      <IconButton name="expand_annotations" onClick={onExpand}>
        <OpenInFullIcon />
      </IconButton>
    )}
  </DataGridToolbar>
);

interface GcnNotesTableProps {
  gcnNotes: any[];
  canExpand?: boolean;
  title?: string;
  defaultOpen?: boolean;
}

const GcnNotesTable = ({
  gcnNotes,
  canExpand = true,
  title = "",
  defaultOpen = true,
}: GcnNotesTableProps) => {
  const { classes } = useStyles();

  const [open, setOpen] = useState(defaultOpen);
  const [openGCNNotes, setOpenGCNNotes] = useState(false);

  const handleClose = () => {
    setOpenGCNNotes(false);
  };

  const tableData = (gcnNotes || []).map((gcnNote, index) => {
    const { dateobs, status, explanation, notes } = gcnNote;
    return { id: index, dateobs, status, explanation, notes };
  });

  return (
    <div className={classes.container}>
      <Box sx={{ width: "100%", flex: 1, minHeight: canExpand ? 0 : "78vh" }}>
        <StyledDataGrid
          columns={columns}
          rows={tableData}
          initialState={{
            pagination: { paginationModel: { pageSize: canExpand ? 5 : 25 } },
          }}
          pageSizeOptions={[5, 25, 50, 100]}
          hideFooter={tableData.length <= (canExpand ? 5 : 25)}
          slots={{ toolbar: GcnNotesToolbar }}
          slotProps={{
            toolbar: {
              title,
              open,
              onToggle: () => setOpen(!open),
              onExpand: canExpand ? () => setOpenGCNNotes(true) : undefined,
            },
          }}
          showToolbar
          collapsed={!open}
        />
      </Box>
      <div>
        {openGCNNotes && (
          <Dialog
            open={openGCNNotes}
            onClose={handleClose}
            style={{ height: "100vh" }}
            fullScreen
          >
            <DialogTitle>
              <Typography variant="h6">GCN Notes</Typography>
              <IconButton
                aria-label="close"
                onClick={handleClose}
                sx={{
                  position: "absolute",
                  right: 8,
                  top: 8,
                  color: (colorTheme) => colorTheme.palette.grey[500],
                }}
              >
                <CloseIcon />
              </IconButton>
            </DialogTitle>
            <DialogContent dividers className={classes.dialogContent}>
              <GcnNotesTable gcnNotes={gcnNotes} canExpand={false} />
            </DialogContent>
          </Dialog>
        )}
      </div>
    </div>
  );
};

export default GcnNotesTable;
