import { useState } from "react";
import AltRouteIcon from "@mui/icons-material/AltRoute";
import DeleteIcon from "@mui/icons-material/Delete";
import Alert from "@mui/material/Alert";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AddIcon from "@mui/icons-material/Add";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import Chip from "@mui/material/Chip";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useCreateCampaignPlanFromDefaultMutation } from "../../ducks/campaign";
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
  loading?: boolean;
}

const PHASE_WINDOWS: Record<
  "gw" | "neutrino",
  Record<string, [number, number]>
> = {
  gw: {
    prompt: [0, 60],
    search: [60, 1440],
    characterization: [1440, 20160],
  },
  neutrino: {
    prompt: [0, 1440],
    search: [0, 14400],
    characterization: [0, 43200],
  },
};

const slugifyPlanKey = (name: string) => {
  const cleaned = String(name || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^[-_]+|[-_]+$/g, "");
  return cleaned && /^[a-z0-9]/.test(cleaned)
    ? cleaned.slice(0, 64)
    : "default";
};

const inferTriggerType = (filters: any): "gw" | "neutrino" => {
  const tags: string[] = Array.isArray(filters?.gcn_tags)
    ? filters.gcn_tags
    : [];
  const noticeTypes: string[] = Array.isArray(filters?.notice_types)
    ? filters.notice_types
    : [];
  if (
    tags.some((t) => String(t).toLowerCase() === "icecube") ||
    noticeTypes.some((nt) => String(nt).toUpperCase().includes("ICECUBE"))
  ) {
    return "neutrino";
  }
  return "gw";
};

const DefaultObservationPlanTable = ({
  instruments,
  telescopes,
  default_observation_plans,
  managePermission = false,
  loading = false,
}: DefaultObservationPlanTableProps) => {
  const dispatch = useAppDispatch();
  const [deleteDefaultObservationPlanMutation] =
    useDeleteDefaultObservationPlanMutation();
  const [createCampaignPlanFromDefault, { isLoading: isCopying }] =
    useCreateCampaignPlanFromDefaultMutation();
  const [newDialogOpen, setNewDialogOpen] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [defaultObservationPlanToDelete, setDefaultObservationPlanToDelete] =
    useState<any>(null);
  const [planToCopy, setPlanToCopy] = useState<any>(null);
  const [copyPlanKey, setCopyPlanKey] = useState("default");
  const [copyTriggerType, setCopyTriggerType] = useState<"gw" | "neutrino">(
    "gw",
  );
  const [copyMode, setCopyMode] = useState<"rehearsal" | "production">(
    "rehearsal",
  );
  const [copyPhase, setCopyPhase] = useState("search");
  const [copyStartMinute, setCopyStartMinute] = useState(60);
  const [copyEndMinute, setCopyEndMinute] = useState(1440);
  const [copyAutoSend, setCopyAutoSend] = useState(false);

  const openCopyDialog = (row: any) => {
    const inferredTrigger = inferTriggerType(row.filters);
    setPlanToCopy(row);
    setCopyPlanKey(slugifyPlanKey(row.default_plan_name));
    setCopyTriggerType(inferredTrigger);
    setCopyMode("rehearsal");
    setCopyPhase("search");
    setCopyStartMinute(inferredTrigger === "neutrino" ? 0 : 60);
    setCopyEndMinute(1440);
    setCopyAutoSend(Boolean(row.auto_send));
  };

  const closeCopyDialog = () => {
    setPlanToCopy(null);
  };

  const handleCopyToCampaign = async () => {
    if (!planToCopy?.allocation?.group_id) return;
    try {
      const created = await createCampaignPlanFromDefault({
        groupId: planToCopy.allocation.group_id,
        default_observation_plan_id: planToCopy.id,
        plan_key: copyPlanKey,
        trigger_type: copyTriggerType,
        mode: copyMode,
        dry_run: copyMode === "rehearsal",
        phase: copyPhase,
        start_minute: Number(copyStartMinute),
        end_minute: Number(copyEndMinute),
        auto_send: copyAutoSend,
      }).unwrap();
      dispatch(
        showNotification(
          `Copied into ${created.mode} campaign plan "${created.plan_key}" (v${created.version})`,
        ),
      );
      closeCopyDialog();
    } catch {
      // error notification handled by the baseQuery
    }
  };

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

  const renderActions = (params: any) => {
    if (!managePermission) return null;
    return (
      <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
        <Tooltip title="Copy into a coordinated campaign plan">
          <IconButton
            size="small"
            aria-label="Copy to campaign plan"
            onClick={() => openCopyDialog(params.row)}
          >
            <AltRouteIcon fontSize="small" />
          </IconButton>
        </Tooltip>
        <Tooltip title="Delete default observation plan">
          <IconButton
            size="small"
            id="delete_button"
            aria-label="Delete default observation plan"
            onClick={() => openDeleteDialog(params.row.id)}
          >
            <DeleteIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      </Stack>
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
      headerName: "Actions",
      width: 110,
      sortable: false,
      filterable: false,
      renderCell: renderActions,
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
        loading={loading}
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
      <Dialog
        open={Boolean(planToCopy)}
        onClose={closeCopyDialog}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Copy Default Plan to Coordinated Campaign</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2} sx={{ pt: 0.5 }}>
            {planToCopy && (
              <Typography variant="body2" color="text.secondary">
                Source:{" "}
                <strong>
                  {getObservationPlanTitle(planToCopy) ||
                    planToCopy.default_plan_name}
                </strong>
              </Typography>
            )}
            <Alert severity="info" variant="outlined">
              {copyTriggerType === "gw"
                ? "Copies the allocation, the payload and the HasNS, HasRemnant, FAR, area_90 and distmean filters. Other filters are not copied. Without its own filter, the campaign uses area_90 ≤ 300 deg², distance ≤ 300 Mpc and HasNS ≥ 0.5."
                : "Copies the allocation, the payload and the IceCube notice types. Other filters are not copied."}{" "}
              The default plan keeps running until you delete it.
            </Alert>
            <TextField
              label="Campaign plan key"
              size="small"
              value={copyPlanKey}
              onChange={(e) => setCopyPlanKey(e.target.value)}
              helperText="Lowercase letters, digits, hyphens, or underscores. An existing key gets a new version that replaces its plan."
              fullWidth
            />
            <Stack direction="row" spacing={1.5}>
              <TextField
                select
                label="Trigger type"
                size="small"
                value={copyTriggerType}
                onChange={(e) => {
                  const next = e.target.value as "gw" | "neutrino";
                  setCopyTriggerType(next);
                  setCopyPhase("search");
                  setCopyStartMinute(next === "neutrino" ? 0 : 60);
                  setCopyEndMinute(1440);
                }}
                fullWidth
              >
                <MenuItem value="gw">GW</MenuItem>
                <MenuItem value="neutrino">Neutrino</MenuItem>
              </TextField>
              <TextField
                select
                label="Mode"
                size="small"
                value={copyMode}
                onChange={(e) =>
                  setCopyMode(e.target.value as "rehearsal" | "production")
                }
                fullWidth
              >
                <MenuItem value="rehearsal">Rehearsal (dry run)</MenuItem>
                <MenuItem value="production">Production</MenuItem>
              </TextField>
            </Stack>
            <Stack direction="row" spacing={1.5}>
              <TextField
                select
                label="Phase"
                size="small"
                value={copyPhase}
                onChange={(e) => {
                  setCopyPhase(e.target.value);
                  const [start, end] = PHASE_WINDOWS[copyTriggerType][
                    e.target.value
                  ] as [number, number];
                  setCopyStartMinute(start);
                  setCopyEndMinute(end);
                }}
                fullWidth
              >
                <MenuItem value="prompt">prompt</MenuItem>
                <MenuItem value="search">search</MenuItem>
                <MenuItem value="characterization">characterization</MenuItem>
              </TextField>
              <TextField
                label="Start (min)"
                type="number"
                size="small"
                value={copyStartMinute}
                onChange={(e) => setCopyStartMinute(Number(e.target.value))}
                fullWidth
              />
              <TextField
                label="End (min)"
                type="number"
                size="small"
                value={copyEndMinute}
                onChange={(e) => setCopyEndMinute(Number(e.target.value))}
                fullWidth
              />
            </Stack>
            <FormControlLabel
              control={
                <Checkbox
                  size="small"
                  checked={copyAutoSend}
                  onChange={(e) => setCopyAutoSend(e.target.checked)}
                />
              }
              label="Automatically send observation plan to telescope queue"
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button secondary onClick={closeCopyDialog}>
            Cancel
          </Button>
          <Button
            primary
            disabled={isCopying || !copyPlanKey.trim()}
            onClick={handleCopyToCampaign}
          >
            Create campaign plan
          </Button>
        </DialogActions>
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
