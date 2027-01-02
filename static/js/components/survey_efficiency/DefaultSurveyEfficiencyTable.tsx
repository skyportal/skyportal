import { useState } from "react";
import DeleteIcon from "@mui/icons-material/Delete";
import CloseIcon from "@mui/icons-material/Close";
import IconButton from "@mui/material/IconButton";
import AddIcon from "@mui/icons-material/Add";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useDeleteDefaultSurveyEfficiencyMutation } from "../../ducks/default_survey_efficiencies";
import StyledDataGrid, {
  DataGridToolbar,
  FULL_PAGE_HEIGHT_WITH_TABS,
} from "../StyledDataGrid";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import NewDefaultSurveyEfficiency from "./NewDefaultSurveyEfficiency";
import {
  formatModelLabel,
  formatOptionalParams,
} from "./surveyEfficiencyConfig";
import { useIsReadOnly } from "../../ducks/profile";

interface DefaultSurveyEfficiencyTableProps {
  default_survey_efficiencies: any[];
}

const DefaultSurveyEfficiencyTable = ({
  default_survey_efficiencies,
}: DefaultSurveyEfficiencyTableProps) => {
  const dispatch = useAppDispatch();
  const isReadOnly = useIsReadOnly();
  const [deleteDefaultSurveyEfficiencyMutation] =
    useDeleteDefaultSurveyEfficiencyMutation();

  const [newDialogOpen, setNewDialogOpen] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [defaultSurveyEfficiencyToDelete, setDefaultSurveyEfficiencyToDelete] =
    useState<any>(null);

  const openNewDialog = () => {
    setNewDialogOpen(true);
  };
  const closeNewDialog = () => {
    setNewDialogOpen(false);
  };

  const openDeleteDialog = (id: any) => {
    setDeleteDialogOpen(true);
    setDefaultSurveyEfficiencyToDelete(id);
  };
  const closeDeleteDialog = () => {
    setDeleteDialogOpen(false);
    setDefaultSurveyEfficiencyToDelete(null);
  };

  const deleteDefaultSurveyEfficiency = () => {
    deleteDefaultSurveyEfficiencyMutation(defaultSurveyEfficiencyToDelete)
      .unwrap()
      .then(() => {
        dispatch(showNotification("Default survey efficiency deleted"));
        closeDeleteDialog();
      })
      .catch(() => {
        // error notification handled by the base query
      });
  };

  const renderDelete = (params: any) => {
    if (isReadOnly) return null;
    return (
      <IconButton color="error" onClick={() => openDeleteDialog(params.row.id)}>
        <DeleteIcon />
      </IconButton>
    );
  };

  const columns: any[] = [
    {
      field: "defaultSurveyEfficiency",
      headerName: "Default Plan",
      flex: 1.2,
      minWidth: 160,
      filterable: false,
      valueGetter: (_value: any, row: any) =>
        row.default_observationplan_request?.default_plan_name || "",
    },
    {
      field: "modelName",
      headerName: "Model",
      flex: 1,
      minWidth: 130,
      filterable: false,
      valueGetter: (_value: any, row: any) =>
        formatModelLabel(row.payload?.modelName),
    },
    {
      field: "numInjections",
      headerName: "Injections",
      flex: 0.8,
      minWidth: 110,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => row.payload?.numberInjections,
    },
    {
      field: "numDetections",
      headerName: "Min Det.",
      flex: 0.7,
      minWidth: 95,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => row.payload?.numberDetections,
    },
    {
      field: "detectionThreshold",
      headerName: "SNR (σ)",
      flex: 0.7,
      minWidth: 95,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => row.payload?.detectionThreshold,
    },
    {
      field: "phaseWindow",
      headerName: "Phase Window (d)",
      flex: 0.9,
      minWidth: 135,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => {
        const minP = row.payload?.minimumPhase ?? 0;
        const maxP = row.payload?.maximumPhase;
        return maxP != null ? `${minP} – ${maxP}` : "";
      },
    },
    {
      field: "cumProb",
      headerName: "Cum. Prob.",
      flex: 0.8,
      minWidth: 105,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) => row.payload?.localizationCumprob,
    },
    {
      field: "injectionParameters",
      headerName: "Parameters",
      flex: 1.3,
      minWidth: 170,
      sortable: false,
      filterable: false,
      valueGetter: (_value: any, row: any) =>
        formatOptionalParams(
          row.payload?.modelName,
          row.payload?.optionalInjectionParameters,
        ) || "—",
    },
    {
      field: "delete",
      headerName: " ",
      width: 72,
      sortable: false,
      filterable: false,
      renderCell: renderDelete,
    },
  ];

  const CustomToolbar = () => (
    <DataGridToolbar
      showQuickFilter={false}
      title="Default Survey Efficiencies"
    >
      {!isReadOnly && (
        <IconButton size="small" onClick={() => openNewDialog()}>
          <AddIcon />
        </IconButton>
      )}
    </DataGridToolbar>
  );

  return (
    <>
      <StyledDataGrid
        height={FULL_PAGE_HEIGHT_WITH_TABS}
        rows={default_survey_efficiencies || []}
        columns={columns}
        getRowId={(row: any) => row.id}
        getRowHeight={() => "auto"}
        pageSizeOptions={[25, 50, 100, { value: -1, label: "All" }]}
        initialState={{ pagination: { paginationModel: { pageSize: -1 } } }}
        slots={{ toolbar: CustomToolbar }}
        showToolbar
      />
      <Dialog
        open={newDialogOpen}
        onClose={closeNewDialog}
        fullWidth
        maxWidth="sm"
        slotProps={{
          paper: {
            sx: {
              borderRadius: 3,
              bgcolor: (theme) =>
                theme.palette.mode === "light"
                  ? "common.white"
                  : "background.paper",
            },
          },
        }}
      >
        <DialogTitle
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            py: 1.75,
          }}
        >
          <Typography variant="h6" component="span" sx={{ fontWeight: 600 }}>
            New Default Survey Efficiency
          </Typography>
          <IconButton
            size="small"
            aria-label="Close"
            onClick={closeNewDialog}
            sx={{ color: "text.secondary" }}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers sx={{ py: 2.5 }}>
          <NewDefaultSurveyEfficiency onClose={closeNewDialog} />
        </DialogContent>
      </Dialog>
      <ConfirmDeletionDialog
        deleteFunction={deleteDefaultSurveyEfficiency}
        dialogOpen={deleteDialogOpen}
        closeDialog={closeDeleteDialog}
        resourceName="default survey efficiency"
      />
    </>
  );
};

export default DefaultSurveyEfficiencyTable;
