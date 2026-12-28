import { useMemo, useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AccountTreeIcon from "@mui/icons-material/AccountTree";
import CloseIcon from "@mui/icons-material/Close";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";

import {
  type Campaign,
  formatDecisionMode,
  normalizeNotifyOnForPlan,
  notifyOnOptionsForPlan,
  type NotifyOn,
  useDeleteCampaignPlanSubscriptionMutation,
  useGetAllCampaignsQuery,
  useGetCampaignPlanSubscriptionsQuery,
  useUpdateCampaignPlanSubscriptionMutation,
} from "../../ducks/campaign";
import JsonCell from "../JsonCell";
import SegmentedControl from "../SegmentedControl";
import StyledDataGrid, {
  DataGridToolbar,
  FULL_PAGE_HEIGHT_WITH_TABS,
} from "../StyledDataGrid";
import {
  CampaignCardContent,
  campaignStateColor,
  showCampaignState,
} from "./Campaigns";

type StateFilter = "all" | "active" | "pending" | "closed" | "stopped";

const STATE_FILTER_OPTIONS: { value: StateFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "active", label: "Active" },
  { value: "pending", label: "Pending" },
  { value: "closed", label: "Closed" },
  { value: "stopped", label: "Stopped" },
];

const formatTriggerType = (triggerType?: string) => {
  if (!triggerType) return "—";
  if (triggerType === "gw") return "GW";
  if (triggerType === "grb") return "GRB";
  if (triggerType === "galactic_sn") return "Galactic SN";
  return triggerType.charAt(0).toUpperCase() + triggerType.slice(1);
};

const SummaryTile = ({
  label,
  value,
  color,
}: {
  label: string;
  value: number;
  color?: string;
}) => (
  <Paper
    elevation={0}
    sx={{
      py: 1,
      px: 2,
      textAlign: "center",
      minWidth: "6.5rem",
      borderRadius: 2,
      border: 1,
      borderColor: "divider",
      bgcolor: (theme) =>
        theme.palette.mode === "light" ? "common.white" : "background.paper",
    }}
  >
    <Typography
      variant="h5"
      sx={{ color, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}
    >
      {value}
    </Typography>
    <Typography variant="caption" color="text.secondary">
      {label}
    </Typography>
  </Paper>
);

const CampaignsPage = () => {
  const [tabIndex, setTabIndex] = useState(0);
  const [stateFilter, setStateFilter] = useState<StateFilter>("all");
  const [selectedCampaignId, setSelectedCampaignId] = useState<number | null>(
    null,
  );

  const {
    data: campaigns = [],
    isLoading: campaignsLoading,
    isError: campaignsError,
    refetch: refetchCampaigns,
  } = useGetAllCampaignsQuery(undefined, { pollingInterval: 15_000 });
  const {
    data: campaignPlans = [],
    isLoading: plansLoading,
    isError: plansError,
  } = useGetCampaignPlanSubscriptionsQuery();
  const [updateSubscription] = useUpdateCampaignPlanSubscriptionMutation();
  const [deleteSubscription] = useDeleteCampaignPlanSubscriptionMutation();

  const updateNotifyPreference = async (
    planId: number,
    nextValue: NotifyOn,
  ) => {
    if (nextValue === "off") {
      await deleteSubscription(planId);
    } else {
      await updateSubscription({ planId, notify_on: nextValue });
    }
  };

  const counts = useMemo(() => {
    const summary = {
      total: campaigns.length,
      active: 0,
      pending: 0,
      closed: 0,
      stopped: 0,
    };
    campaigns.forEach((c) => {
      if (c.state === "active") summary.active += 1;
      else if (c.state === "pending") summary.pending += 1;
      else if (c.state === "closed") summary.closed += 1;
      else if (c.state === "stopped") summary.stopped += 1;
    });
    return summary;
  }, [campaigns]);

  const filteredCampaigns = useMemo(() => {
    if (stateFilter === "all") return campaigns;
    return campaigns.filter((c) => c.state === stateFilter);
  }, [campaigns, stateFilter]);

  const selectedCampaign: Campaign | null = useMemo(
    () => campaigns.find((c) => c.id === selectedCampaignId) ?? null,
    [campaigns, selectedCampaignId],
  );

  const campaignColumns: any[] = [
    {
      field: "id",
      headerName: "ID",
      width: 72,
    },
    {
      field: "event",
      headerName: "GCN Event",
      flex: 1.2,
      minWidth: 185,
      valueGetter: (_value: any, row: Campaign) =>
        row.event_aliases?.[0] || row.event_dateobs || "",
      renderCell: ({ row }: { row: Campaign }) => {
        const primaryAlias = row.event_aliases?.[0];
        if (!row.event_dateobs) return "—";
        return (
          <Stack spacing={0}>
            <Link
              component={RouterLink}
              to={`/gcn_events/${row.event_dateobs}`}
              underline="hover"
              sx={{ fontWeight: 500, fontVariantNumeric: "tabular-nums" }}
            >
              {primaryAlias || row.event_dateobs}
            </Link>
            {primaryAlias && (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ fontVariantNumeric: "tabular-nums" }}
              >
                {row.event_dateobs}
              </Typography>
            )}
          </Stack>
        );
      },
    },
    {
      field: "group_name",
      headerName: "Group",
      flex: 0.9,
      minWidth: 140,
      renderCell: ({ row }: { row: Campaign }) => (
        <Chip
          size="small"
          variant="outlined"
          component={RouterLink}
          to={`/group/${row.group_id}`}
          clickable
          label={row.group_name || `Group ${row.group_id}`}
        />
      ),
    },
    {
      field: "plan_key",
      headerName: "Plan",
      flex: 1.1,
      minWidth: 170,
      renderCell: ({ row }: { row: Campaign }) => (
        <Stack direction="row" spacing={0.75} sx={{ alignItems: "center" }}>
          <Typography variant="body2" sx={{ fontWeight: 500 }}>
            {row.plan_key}
          </Typography>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontVariantNumeric: "tabular-nums" }}
          >
            v{row.plan_version}
          </Typography>
          <Chip
            size="small"
            variant="outlined"
            label={formatTriggerType(row.trigger_type)}
          />
        </Stack>
      ),
    },
    {
      field: "mode",
      headerName: "Mode",
      width: 145,
      renderCell: ({ row }: { row: Campaign }) => (
        <Chip
          size="small"
          variant="outlined"
          color={row.mode === "rehearsal" ? "warning" : "default"}
          label={
            row.mode === "rehearsal"
              ? row.dry_run
                ? "Rehearsal (dry)"
                : "Rehearsal"
              : "Production"
          }
        />
      ),
    },
    {
      field: "state",
      headerName: "State",
      width: 120,
      renderCell: ({ row }: { row: Campaign }) => (
        <Chip
          size="small"
          variant="outlined"
          color={campaignStateColor(row.state)}
          label={showCampaignState(row.state)}
        />
      ),
    },
    {
      field: "steps",
      headerName: "Steps",
      width: 120,
      sortable: false,
      valueGetter: (_value: any, row: Campaign) => row.steps?.length ?? 0,
      renderCell: ({ row }: { row: Campaign }) => {
        const total = row.steps?.length ?? 0;
        const observed = (row.steps ?? []).filter(
          (s) => s.state === "observed",
        ).length;
        return (
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ fontVariantNumeric: "tabular-nums" }}
          >
            {observed} / {total} obs
          </Typography>
        );
      },
    },
    {
      field: "created_at",
      headerName: "Created",
      flex: 0.9,
      minWidth: 165,
      renderCell: ({ value }: { value?: string }) => (
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ fontVariantNumeric: "tabular-nums" }}
        >
          {value ? value.replace("T", " ").slice(0, 19) : "—"}
        </Typography>
      ),
    },
    {
      field: "actions",
      headerName: "Workflow",
      width: 100,
      sortable: false,
      filterable: false,
      renderCell: ({ row }: { row: Campaign }) => (
        <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
          <Tooltip title="Inspect workflow graph & steps">
            <IconButton
              size="small"
              color="primary"
              aria-label={`Inspect workflow for campaign ${row.id}`}
              onClick={() => setSelectedCampaignId(row.id)}
            >
              <AccountTreeIcon fontSize="small" />
            </IconButton>
          </Tooltip>
          {row.public_url && (
            <Tooltip title="Open public campaign page">
              <IconButton
                size="small"
                component="a"
                href={row.public_url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`Public page for campaign ${row.id}`}
              >
                <OpenInNewIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          )}
        </Stack>
      ),
    },
  ];

  const planColumns: any[] = [
    {
      field: "group_name",
      headerName: "Group",
      flex: 0.9,
      minWidth: 150,
      renderCell: ({ row }: any) => (
        <Chip
          size="small"
          variant="outlined"
          component={RouterLink}
          to={`/group/${row.group_id}`}
          clickable
          label={row.group_name}
        />
      ),
    },
    {
      field: "plan_key",
      headerName: "Plan",
      flex: 1,
      minWidth: 165,
      renderCell: ({ row }: any) => (
        <Stack direction="row" spacing={0.75} sx={{ alignItems: "center" }}>
          <Typography variant="body2" sx={{ fontWeight: 500 }}>
            {row.plan_key}
          </Typography>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontVariantNumeric: "tabular-nums" }}
          >
            v{row.version}
          </Typography>
        </Stack>
      ),
    },
    {
      field: "trigger_type",
      headerName: "Trigger",
      width: 120,
      renderCell: ({ value }: { value?: string }) => (
        <Chip
          size="small"
          variant="outlined"
          label={formatTriggerType(value)}
        />
      ),
    },
    {
      field: "mode",
      headerName: "Mode",
      width: 205,
      renderCell: ({ row }: any) => {
        const decisionLabel = formatDecisionMode(row.decision_mode);
        return (
          <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
            <Chip
              size="small"
              variant="outlined"
              color={row.mode === "rehearsal" ? "warning" : "default"}
              label={
                row.mode === "rehearsal"
                  ? row.dry_run
                    ? "Rehearsal (dry)"
                    : "Rehearsal"
                  : "Production"
              }
            />
            {decisionLabel && (
              <Chip
                size="small"
                variant="outlined"
                color="warning"
                label={decisionLabel}
              />
            )}
          </Stack>
        );
      },
    },
    {
      field: "enabled",
      headerName: "Status",
      width: 110,
      valueGetter: (_value: any, row: any) =>
        row.enabled ? "Enabled" : "Disabled",
      renderCell: ({ row }: any) => (
        <Chip
          size="small"
          variant="outlined"
          color={row.enabled ? "success" : "default"}
          label={row.enabled ? "Enabled" : "Disabled"}
        />
      ),
    },
    {
      field: "step_count",
      headerName: "Steps",
      width: 85,
      renderCell: ({ value }: { value?: number }) => (
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{ fontVariantNumeric: "tabular-nums" }}
        >
          {value ?? 0}
        </Typography>
      ),
    },
    {
      field: "criteria",
      headerName: "Trigger Criteria",
      flex: 1.4,
      minWidth: 220,
      sortable: false,
      filterable: false,
      renderCell: ({ row }: any) =>
        row.criteria ? <JsonCell data={row.criteria} /> : null,
    },
    {
      field: "notify_on",
      headerName: "Trigger Alerts",
      width: 235,
      sortable: false,
      filterable: false,
      renderCell: ({ row }: any) => (
        <SegmentedControl<NotifyOn>
          size="small"
          value={normalizeNotifyOnForPlan(row.notify_on, row.decision_mode)}
          options={notifyOnOptionsForPlan(row.decision_mode)}
          onChange={(value) => updateNotifyPreference(row.plan_id, value)}
        />
      ),
    },
  ];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Tabs
        value={tabIndex}
        onChange={(_, newValue) => setTabIndex(newValue)}
        sx={{ borderBottom: 1, borderColor: "divider" }}
      >
        <Tab label="Campaigns" />
        <Tab label="Campaign Plans" />
      </Tabs>

      {(tabIndex === 0 ? campaignsError : plansError) && (
        <Alert severity="error">
          Could not load {tabIndex === 0 ? "campaigns" : "campaign plans"}.
        </Alert>
      )}

      {tabIndex === 0 && (
        <>
          <Paper
            elevation={0}
            sx={{
              p: 2,
              borderRadius: 3,
              border: 1,
              borderColor: "divider",
              bgcolor: (theme) =>
                theme.palette.mode === "light"
                  ? "common.white"
                  : "background.paper",
              boxShadow: "0 1px 2px rgba(16, 24, 40, 0.05)",
            }}
          >
            <Stack
              direction="row"
              spacing={1}
              useFlexGap
              sx={{
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
              }}
            >
              <Typography variant="h6">Campaign overview</Typography>
              <SegmentedControl<StateFilter>
                size="small"
                value={stateFilter}
                options={STATE_FILTER_OPTIONS}
                onChange={setStateFilter}
              />
            </Stack>
            <Stack
              direction="row"
              spacing={1.5}
              useFlexGap
              sx={{ mt: 1.5, flexWrap: "wrap" }}
            >
              <SummaryTile label="Total" value={counts.total} />
              <SummaryTile
                label="Active"
                value={counts.active}
                color="primary.main"
              />
              <SummaryTile
                label="Pending"
                value={counts.pending}
                color="warning.main"
              />
              <SummaryTile
                label="Closed"
                value={counts.closed}
                color="success.main"
              />
              <SummaryTile
                label="Stopped"
                value={counts.stopped}
                color="text.secondary"
              />
            </Stack>
          </Paper>

          <StyledDataGrid
            height={FULL_PAGE_HEIGHT_WITH_TABS}
            rows={filteredCampaigns}
            columns={campaignColumns}
            loading={campaignsLoading}
            getRowId={(row: Campaign) => row.id}
            getRowHeight={() => "auto"}
            initialState={{
              pagination: { paginationModel: { pageSize: 25 } },
              sorting: {
                sortModel: [{ field: "created_at", sort: "desc" }],
              },
            }}
            pageSizeOptions={[10, 25, 50, 100]}
            slots={{ toolbar: DataGridToolbar }}
            slotProps={{
              toolbar: { title: "Coordinated Observing Campaigns" },
            }}
            showToolbar
          />
        </>
      )}

      {tabIndex === 1 && (
        <StyledDataGrid
          height={FULL_PAGE_HEIGHT_WITH_TABS}
          rows={campaignPlans}
          columns={planColumns}
          loading={plansLoading}
          getRowId={(row: any) => row.plan_id}
          getRowHeight={() => "auto"}
          initialState={{
            pagination: { paginationModel: { pageSize: 25 } },
          }}
          pageSizeOptions={[10, 25, 50, 100]}
          slots={{ toolbar: DataGridToolbar }}
          slotProps={{
            toolbar: { title: "Campaign Plans", showExpandAll: true },
          }}
          showToolbar
        />
      )}

      <Dialog
        open={selectedCampaign !== null}
        onClose={() => setSelectedCampaignId(null)}
        maxWidth="lg"
        fullWidth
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
            gap: 1,
          }}
        >
          <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
            <Typography variant="h6" component="span">
              Campaign #{selectedCampaign?.id}
            </Typography>
            {selectedCampaign?.event_dateobs && (
              <Link
                component={RouterLink}
                to={`/gcn_events/${selectedCampaign.event_dateobs}`}
                variant="body2"
                underline="hover"
                onClick={() => setSelectedCampaignId(null)}
              >
                {selectedCampaign.event_aliases?.[0] ||
                  selectedCampaign.event_dateobs}
              </Link>
            )}
          </Stack>
          <IconButton
            size="small"
            aria-label="Close campaign workflow dialog"
            onClick={() => setSelectedCampaignId(null)}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers>
          {selectedCampaign && (
            <CampaignCardContent
              campaign={selectedCampaign}
              onMutated={refetchCampaigns}
            />
          )}
        </DialogContent>
      </Dialog>
    </Box>
  );
};

export default CampaignsPage;
