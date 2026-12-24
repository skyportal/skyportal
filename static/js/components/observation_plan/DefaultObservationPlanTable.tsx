import { useState } from "react";
import DeleteIcon from "@mui/icons-material/Delete";
import IconButton from "@mui/material/IconButton";
import AddIcon from "@mui/icons-material/Add";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import Chip from "@mui/material/Chip";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useDeleteDefaultObservationPlanMutation } from "../../ducks/default_observation_plans";
import StyledDataGrid, {
  DataGridToolbar,
  FULL_PAGE_HEIGHT_WITH_TABS,
} from "../StyledDataGrid";
import Button from "../Button";
import JsonCell from "../JsonCell";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import NewDefaultObservationPlan from "./NewDefaultObservationPlan";

interface DefaultObservationPlanTableProps {
  instruments: any[];
  telescopes: any[];
  default_observation_plans: any[];
  managePermission?: boolean;
}

const DefaultObservationPlanTable = ({
  instruments,
  telescopes,
  default_observation_plans,
  managePermission = false,
}: DefaultObservationPlanTableProps) => {
  const dispatch = useAppDispatch();
  const [deleteDefaultObservationPlanMutation] =
    useDeleteDefaultObservationPlanMutation();
  const [newDialogOpen, setNewDialogOpen] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [defaultObservationPlanToDelete, setDefaultObservationPlanToDelete] =
    useState<any>(null);

  const openDeleteDialog = (id: any) => {
    setDeleteDialogOpen(true);
    setDefaultObservationPlanToDelete(id);
  };
  const closeDeleteDialog = () => {
    setDeleteDialogOpen(false);
    setDefaultObservationPlanToDelete(null);
  };

  const deleteDefaultObservationPlan = async () => {
    try {
      await deleteDefaultObservationPlanMutation(
        defaultObservationPlanToDelete,
      ).unwrap();
      dispatch(showNotification("Default observation plan deleted"));
      closeDeleteDialog();
    } catch {
      // error notification handled by the baseQuery
    }
  };

  const getObservationPlanTitle = (default_observation_plan: any) => {
    const { allocation } = default_observation_plan;
    const { instrument_id } = allocation;
    const instrument = instruments?.filter((i) => i.id === instrument_id)[0];
    const telescope_id = instrument?.telescope_id;
    const telescope = telescopes?.filter((t) => t.id === telescope_id)[0];
    if (!instrument?.name || !telescope?.name) return "";

    return `${instrument.name}/${telescope.nickname} - ${default_observation_plan.default_plan_name}`;
  };

  const renderObservationPlanTitle = (params: any) =>
    getObservationPlanTitle(params.row) || null;

  const renderGcnEventFilters = (params: any) => {
    const default_observation_plan = params.row;
    if (!default_observation_plan?.filters) return null;

    return <JsonCell data={default_observation_plan.filters} />;
  };

  const renderPayload = (params: any) => <JsonCell data={params.row.payload} />;

  const renderAutoSend = (params: any) => {
    const default_observation_plan = params.row;
    if (!default_observation_plan?.auto_send) return <Chip label="No" />;

    return <Chip label="Yes" color="success" />;
  };

  const formatCampaignPlan = (campaignPlan: any) => {
    if (!campaignPlan) return "Standalone";
    return `${campaignPlan.plan_key} (${campaignPlan.trigger_type}/${campaignPlan.mode} v${campaignPlan.version})`;
  };

  const renderCampaignPlan = (params: any) => {
    const campaignPlan = params.row?.campaign_plan;
    if (!campaignPlan) {
      return <Chip label="Standalone" size="small" variant="outlined" />;
    }
    return (
      <Chip
        label={formatCampaignPlan(campaignPlan)}
        size="small"
        color="primary"
        variant="outlined"
      />
    );
  };

  const renderDelete = (params: any) => {
    if (!managePermission) return null;
    return (
      <Button
        id="delete_button"
        onClick={() => openDeleteDialog(params.row.id)}
      >
        <DeleteIcon />
      </Button>
    );
  };

  const columns: any[] = [
    {
      field: "defaultObservationPlan",
      headerName: "Default Observation Plan",
      flex: 1,
      minWidth: 220,
      filterable: false,
      valueGetter: (_value: any, row: any) => getObservationPlanTitle(row),
      renderCell: renderObservationPlanTitle,
    },
    {
      field: "Event Filters",
      headerName: "GCN Event Filters",
      flex: 1,
      minWidth: 180,
      sortable: false,
      filterable: false,
      renderCell: renderGcnEventFilters,
    },
    {
      field: "payload",
      headerName: "Payload",
      flex: 1,
      minWidth: 180,
      sortable: false,
      filterable: false,
      renderCell: renderPayload,
    },
    {
      field: "campaignPlan",
      headerName: "Campaign Plan",
      flex: 1,
      minWidth: 180,
      filterable: false,
      valueGetter: (_value: any, row: any) =>
        formatCampaignPlan(row.campaign_plan),
      renderCell: renderCampaignPlan,
    },
    {
      field: "auto_send",
      headerName: "Automatically send to queue?",
      flex: 1,
      minWidth: 200,
      filterable: false,
      valueGetter: (_value: any, row: any) => (row.auto_send ? "Yes" : "No"),
      renderCell: renderAutoSend,
    },
    {
      field: "delete",
      headerName: " ",
      width: 90,
      sortable: false,
      filterable: false,
      renderCell: renderDelete,
    },
  ];

  const CustomToolbar = () => (
    <DataGridToolbar title="Default Observation Plans" showExpandAll>
      {managePermission && (
        <IconButton size="small" onClick={() => setNewDialogOpen(true)}>
          <AddIcon />
        </IconButton>
      )}
    </DataGridToolbar>
  );

  return (
    <>
      <StyledDataGrid
        height={FULL_PAGE_HEIGHT_WITH_TABS}
        rows={default_observation_plans || []}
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
        onClose={() => setNewDialogOpen(false)}
        maxWidth="md"
      >
        <DialogTitle>New Default Observation Plan</DialogTitle>
        <DialogContent dividers>
          <NewDefaultObservationPlan onClose={() => setNewDialogOpen(false)} />
        </DialogContent>
      </Dialog>
      <ConfirmDeletionDialog
        deleteFunction={deleteDefaultObservationPlan}
        dialogOpen={deleteDialogOpen}
        closeDialog={closeDeleteDialog}
        resourceName="default observation plan"
      />
    </>
  );
};

export default DefaultObservationPlanTable;
