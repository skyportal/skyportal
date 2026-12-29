import { useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";

import {
  type Campaign,
  type CampaignDecisionAction,
  formatDecisionMode,
  normalizeNotifyOnForPlan,
  notifyOnOptionsForPlan,
  type NotifyOn,
  type QualityStatus,
  useDecideCampaignMutation,
  useDeleteCampaignPlanSubscriptionMutation,
  useGetCampaignsQuery,
  useUpdateCampaignPlanSubscriptionMutation,
} from "../../ducks/campaign";
import Button from "../Button";
import SegmentedControl from "../SegmentedControl";
import CampaignFlowGraph from "./CampaignFlowGraph";

export const showCampaignState = (state: string) => state.replaceAll("_", " ");

export const campaignStateColor = (
  state: string,
): "success" | "warning" | "error" | "primary" | "default" => {
  if (state === "closed") return "success";
  if (state === "active") return "primary";
  if (state === "pending") return "warning";
  if (state === "failed") return "error";
  return "default";
};

export const stepStateColor = (
  state: string,
): "success" | "warning" | "error" | "primary" | "secondary" | "default" => {
  if (state === "observed") return "success";
  if (state === "awaiting_approval") return "secondary";
  if (["queued", "sending", "planned", "planning"].includes(state))
    return "primary";
  if (["failed", "expired", "review_send", "review_cancel"].includes(state))
    return "error";
  return "default";
};

const qualityChipColor = (
  qualityState: string,
): "success" | "warning" | "error" | "default" => {
  if (qualityState === "pass") return "success";
  if (qualityState === "warn") return "warning";
  if (qualityState === "fail") return "error";
  return "default";
};

export const CampaignCardContent = ({
  campaign,
  onMutated,
}: {
  campaign: Campaign;
  onMutated?: () => void;
}) => {
  const [decide, { isLoading }] = useDecideCampaignMutation();
  const [updateSubscription] = useUpdateCampaignPlanSubscriptionMutation();
  const [deleteSubscription] = useDeleteCampaignPlanSubscriptionMutation();
  const [selectedStepKey, setSelectedStepKey] = useState<string | null>(null);
  const [adoptStep, setAdoptStep] = useState<Campaign["steps"][number] | null>(
    null,
  );
  const [adoptSelectedId, setAdoptSelectedId] = useState<string>("");
  const [adoptManualId, setAdoptManualId] = useState<string>("");

  const openAdoptDialog = (step: Campaign["steps"][number]) => {
    const candidates = (
      (step.request_kind === "followup"
        ? campaign.adoptable_followup_requests
        : campaign.adoptable_observation_plans) ?? []
    ).filter(
      (req) =>
        step.instrument_id == null || req.instrument_id === step.instrument_id,
    );
    setAdoptStep(step);
    setAdoptSelectedId(candidates[0] ? String(candidates[0].id) : "");
    setAdoptManualId("");
  };

  const closeAdoptDialog = () => {
    setAdoptStep(null);
    setAdoptSelectedId("");
    setAdoptManualId("");
  };

  const updateNotifyPreference = async (
    planId: number,
    nextValue: NotifyOn,
  ) => {
    if (nextValue === "off") {
      const result = await deleteSubscription(planId);
      if ("data" in result) onMutated?.();
    } else {
      const result = await updateSubscription({ planId, notify_on: nextValue });
      if ("data" in result) onMutated?.();
    }
  };

  const submitDecision = async (
    action: CampaignDecisionAction,
    options?: {
      dryRun?: boolean;
      step?: string;
      requestId?: number;
      followupRequestId?: number;
      outcome?: "observed" | "failed";
      qualityStatus?: QualityStatus;
    },
  ): Promise<boolean> => {
    if (
      action === "approve" &&
      !window.confirm(
        options?.dryRun
          ? "Approve this rehearsal campaign? Dry-run steps will simulate dispatch without contacting facilities."
          : "Approve follow-up for this campaign, including automatic facility submissions shown below?",
      )
    ) {
      return false;
    }
    if (
      action === "publish" &&
      !window.confirm(
        options?.dryRun
          ? "Publish this rehearsal campaign to the unauthenticated public pages? It will carry a rehearsal banner."
          : "Publish this campaign to the unauthenticated public campaign and GCN event pages?",
      )
    ) {
      return false;
    }
    const result = await decide({
      campaignId: campaign.id,
      action,
      ...(options?.step ? { step: options.step } : {}),
      ...(options?.requestId != null ? { request_id: options.requestId } : {}),
      ...(options?.followupRequestId != null
        ? { followup_request_id: options.followupRequestId }
        : {}),
      ...(options?.outcome ? { outcome: options.outcome } : {}),
      ...(options?.qualityStatus
        ? { quality_status: options.qualityStatus }
        : {}),
    });
    if (!("data" in result)) return false;
    onMutated?.();
    return true;
  };

  return (
    <Stack spacing={1.5}>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: "center", flexWrap: "wrap" }}
      >
        <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
          <Link
            component={RouterLink}
            to={`/group/${campaign.group_id}`}
            underline="hover"
            color="inherit"
          >
            {campaign.group_name || `Group ${campaign.group_id}`}
          </Link>
          {campaign.plan_key && campaign.plan_key !== "default"
            ? ` · ${campaign.plan_key}`
            : ""}
        </Typography>
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ fontVariantNumeric: "tabular-nums" }}
        >
          v{campaign.plan_version}
        </Typography>
        <Chip
          size="small"
          variant="outlined"
          color={campaignStateColor(campaign.state)}
          label={showCampaignState(campaign.state)}
        />
        {formatDecisionMode(campaign.decision_mode) && (
          <Chip
            size="small"
            variant="outlined"
            color="warning"
            label={formatDecisionMode(campaign.decision_mode)}
          />
        )}
        {campaign.mode === "rehearsal" && (
          <Chip
            size="small"
            variant="outlined"
            color="warning"
            label={campaign.dry_run ? "Rehearsal (dry run)" : "Rehearsal"}
          />
        )}
        {campaign.is_public && (
          <Chip size="small" variant="outlined" color="info" label="Public" />
        )}
        {campaign.public_url && (
          <Link
            href={campaign.public_url}
            target="_blank"
            rel="noopener noreferrer"
            variant="caption"
            sx={{ display: "inline-flex", alignItems: "center", gap: 0.25 }}
          >
            Public campaign
            <OpenInNewIcon sx={{ fontSize: 13 }} />
          </Link>
        )}
        {campaign.public_event_url && (
          <Link
            href={campaign.public_event_url}
            target="_blank"
            rel="noopener noreferrer"
            variant="caption"
            sx={{ display: "inline-flex", alignItems: "center", gap: 0.25 }}
          >
            Public event
            <OpenInNewIcon sx={{ fontSize: 13 }} />
          </Link>
        )}
        <Stack
          direction="row"
          spacing={0.75}
          sx={{ alignItems: "center", ml: "auto" }}
        >
          <Typography variant="caption" color="text.secondary">
            Trigger alerts:
          </Typography>
          <SegmentedControl<NotifyOn>
            size="small"
            value={normalizeNotifyOnForPlan(
              campaign.my_notification_subscription,
              campaign.decision_mode,
            )}
            options={notifyOnOptionsForPlan(campaign.decision_mode)}
            onChange={(value) =>
              updateNotifyPreference(campaign.plan_id, value)
            }
          />
        </Stack>
      </Stack>

      {campaign.stop_reason && (
        <Alert severity="info" variant="outlined" sx={{ py: 0.25 }}>
          {campaign.stop_reason}
        </Alert>
      )}

      <CampaignFlowGraph
        campaignId={campaign.id}
        steps={campaign.steps}
        selectedStepKey={selectedStepKey}
        onSelectStep={(stepKey) => {
          setSelectedStepKey(stepKey);
          document
            .getElementById(`campaign-${campaign.id}-step-${stepKey}`)
            ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }}
      />

      <Stack spacing={1}>
        {campaign.steps.map((step) => {
          const isSelected = selectedStepKey === step.key;
          return (
            <Box
              key={step.key}
              id={`campaign-${campaign.id}-step-${step.key}`}
              onClick={() => setSelectedStepKey(step.key)}
              sx={(theme) => ({
                p: 1.25,
                borderRadius: 2,
                border: 1,
                borderColor: isSelected ? "primary.main" : "divider",
                bgcolor: isSelected
                  ? alpha(
                      theme.palette.primary.main,
                      theme.palette.mode === "dark" ? 0.14 : 0.05,
                    )
                  : "transparent",
                transition:
                  "border-color 120ms ease, background-color 120ms ease",
              })}
            >
              <Stack
                direction={{ xs: "column", sm: "row" }}
                spacing={1}
                sx={{
                  justifyContent: "space-between",
                  alignItems: { xs: "flex-start", sm: "center" },
                }}
              >
                <Stack spacing={0.25} sx={{ minWidth: 0 }}>
                  <Stack
                    direction="row"
                    spacing={0.75}
                    useFlexGap
                    sx={{ alignItems: "center", flexWrap: "wrap" }}
                  >
                    <Typography variant="body2" sx={{ fontWeight: 600 }}>
                      {step.key}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      {step.phase} ·{" "}
                      {step.request_kind === "followup"
                        ? "Follow-up"
                        : "Obs plan"}{" "}
                      ·{" "}
                      {step.instrument_name ||
                        `Allocation ${step.allocation_id}`}
                      {step.request_id && ` · Plan #${step.request_id}`}
                      {step.followup_request_id &&
                        ` · Request #${step.followup_request_id}`}
                    </Typography>
                    <Chip
                      size="small"
                      variant="outlined"
                      color={stepStateColor(step.state)}
                      label={showCampaignState(step.state)}
                    />
                    {step.context?.adopted_request && (
                      <Chip
                        size="small"
                        variant="outlined"
                        color="info"
                        label="Linked by hand"
                      />
                    )}
                    {step.quality_state && (
                      <Chip
                        size="small"
                        color={qualityChipColor(step.quality_state)}
                        label={`Quality: ${step.quality_state}`}
                      />
                    )}
                  </Stack>

                  <Typography
                    variant="caption"
                    color="text.secondary"
                    sx={{ fontVariantNumeric: "tabular-nums" }}
                  >
                    T0 + {step.start_minute}–{step.end_minute} min
                    {step.auto_send && " · Automatic facility submission"}
                    {step.require_approval && " · Trigger advocate approval"}
                    {step.approval_timeout_minutes &&
                      ` (${step.approval_timeout_minutes}m timeout)`}
                    {step.counterpart &&
                      ` · ${
                        step.counterpart === "confirmed"
                          ? "Confirmed counterpart"
                          : step.counterpart === "saved"
                            ? "Saved source"
                            : "Broker candidate"
                      } required`}
                    {(step.max_candidates ?? 1) > 1 &&
                      ` · Up to ${step.max_candidates} candidates (${step.followups?.length ?? 0} selected)`}
                    {step.cancel_on_confirmed_counterpart &&
                      " · Auto-halts on confirmed counterpart"}
                    {step.context?.counterpart &&
                      (step.max_candidates ?? 1) <= 1 &&
                      ` · Target ${step.context.counterpart.obj_id}`}
                    {step.state === "awaiting_approval" &&
                      step.context?.candidates &&
                      ` · Targets ${step.context.candidates.join(", ")}`}
                    {step.check_observability && " · Observability check"}
                    {step.require_quality_check && " · Quality gate"}
                    {step.start_after &&
                      ` · After ${step.start_after} observes`}
                    {step.fallback_for &&
                      ` · Fallback for ${step.fallback_for}`}
                    {step.cancel_if_observed &&
                      ` · Cancel if ${step.cancel_if_observed} observes`}
                  </Typography>

                  {step.message && (
                    <Typography variant="caption" color="text.primary">
                      {step.message}
                    </Typography>
                  )}

                  {step.context?.survey_sim && (
                    <Stack spacing={0.25}>
                      {(["planned", "observed"] as const).map((stage) => {
                        const sim = step.context?.survey_sim?.[stage];
                        if (!sim) return null;
                        const pct = (val: number | null | undefined) =>
                          val != null ? `${(val * 100).toFixed(1)}%` : null;
                        const parts: string[] = [];
                        if (sim.efficiency != null) {
                          parts.push(`${pct(sim.efficiency)} recovery`);
                        }
                        if (sim.prob_2d != null) {
                          parts.push(`${pct(sim.prob_2d)} 2D`);
                        }
                        if (sim.prob_3d != null) {
                          parts.push(`${pct(sim.prob_3d)} 3D`);
                        }
                        if (sim.n_detected != null && sim.n_simulated != null) {
                          parts.push(
                            `${sim.n_detected}/${sim.n_simulated} detected`,
                          );
                        }
                        const summaryText =
                          parts.length > 0
                            ? parts.join(" · ")
                            : sim.status || "queued";
                        return (
                          <Typography
                            key={stage}
                            variant="caption"
                            color={
                              sim.status === "failure"
                                ? "error.main"
                                : "text.secondary"
                            }
                            sx={{ fontVariantNumeric: "tabular-nums" }}
                          >
                            survey-sim ({stage}): {summaryText}
                            {sim.analysis_id != null &&
                              campaign.event_dateobs && (
                                <>
                                  {" · "}
                                  <Link
                                    component={RouterLink}
                                    to={`/gcn_events/${campaign.event_dateobs}/analysis/${sim.analysis_id}`}
                                    underline="hover"
                                  >
                                    Analysis #{sim.analysis_id}
                                  </Link>
                                </>
                              )}
                          </Typography>
                        );
                      })}
                    </Stack>
                  )}

                  {step.followups && step.followups.length > 0 && (
                    <Stack
                      direction="row"
                      spacing={0.75}
                      useFlexGap
                      sx={{ pt: 0.5, flexWrap: "wrap" }}
                    >
                      {step.followups.map((child) => (
                        <Tooltip key={child.id} title={child.message ?? ""}>
                          <Chip
                            size="small"
                            variant="outlined"
                            component={RouterLink}
                            clickable
                            to={`/source/${encodeURIComponent(child.obj_id)}`}
                            label={`${child.obj_id} · ${showCampaignState(child.state)}`}
                            color={stepStateColor(child.state)}
                          />
                        </Tooltip>
                      ))}
                    </Stack>
                  )}
                </Stack>

                <Stack
                  direction="row"
                  spacing={0.75}
                  useFlexGap
                  sx={{ flexWrap: "wrap", flexShrink: 0 }}
                >
                  {campaign.can_manage &&
                    !campaign.stopped_at &&
                    ["pending", "active"].includes(campaign.state) &&
                    !step.request_id &&
                    !step.followup_request_id &&
                    (step.max_candidates ?? 1) <= 1 &&
                    ["waiting", "awaiting_approval", "expired"].includes(
                      step.state,
                    ) && (
                      <Button
                        size="small"
                        secondary
                        disabled={isLoading}
                        onClick={() => openAdoptDialog(step)}
                      >
                        {step.request_kind === "followup"
                          ? "Link existing follow-up"
                          : "Link existing plan"}
                      </Button>
                    )}
                  {campaign.can_manage &&
                    !campaign.stopped_at &&
                    ["pending", "active"].includes(campaign.state) &&
                    !["sending", "canceling"].includes(step.state) &&
                    Boolean(step.context?.adopted_request) && (
                      <Button
                        size="small"
                        secondary
                        disabled={isLoading}
                        onClick={() =>
                          submitDecision("detach_request", { step: step.key })
                        }
                      >
                        Detach linked request
                      </Button>
                    )}
                  {campaign.can_manage &&
                    campaign.state === "active" &&
                    !campaign.stopped_at &&
                    step.state === "awaiting_approval" && (
                      <>
                        <Button
                          size="small"
                          secondary
                          disabled={isLoading}
                          onClick={() =>
                            submitDecision("approve_step", { step: step.key })
                          }
                        >
                          Approve
                        </Button>
                        <Button
                          size="small"
                          secondary
                          disabled={isLoading}
                          onClick={() =>
                            submitDecision("reject_step", { step: step.key })
                          }
                        >
                          Reject
                        </Button>
                      </>
                    )}
                  {campaign.can_manage &&
                    campaign.state === "active" &&
                    !campaign.stopped_at &&
                    step.request_kind === "followup" &&
                    step.state === "planned" && (
                      <Button
                        size="small"
                        secondary
                        disabled={
                          isLoading || Boolean(step.context?.send_requested)
                        }
                        onClick={() =>
                          submitDecision("send_step", { step: step.key })
                        }
                      >
                        Send request
                      </Button>
                    )}
                  {campaign.can_manage &&
                    campaign.mode === "rehearsal" &&
                    campaign.state === "active" &&
                    !campaign.stopped_at &&
                    (step.state === "planned" ||
                      (campaign.dry_run && step.state === "queued")) && (
                      <>
                        <Button
                          size="small"
                          secondary
                          disabled={isLoading}
                          onClick={() =>
                            submitDecision("simulate_execution", {
                              step: step.key,
                              outcome: "observed",
                            })
                          }
                        >
                          Simulate observed
                        </Button>
                        <Button
                          size="small"
                          secondary
                          disabled={isLoading}
                          onClick={() =>
                            submitDecision("simulate_execution", {
                              step: step.key,
                              outcome: "failed",
                            })
                          }
                        >
                          Simulate failed
                        </Button>
                      </>
                    )}
                  {campaign.can_manage &&
                    step.state === "observed" &&
                    (step.require_quality_check ||
                      step.quality_state === "pending") && (
                      <SegmentedControl
                        size="small"
                        value={step.quality_state}
                        options={[
                          { value: "pass", label: "QA Pass" },
                          { value: "warn", label: "QA Warn" },
                          { value: "fail", label: "QA Fail" },
                        ]}
                        onChange={(status) =>
                          submitDecision("record_quality", {
                            step: step.key,
                            qualityStatus: status as QualityStatus,
                          })
                        }
                      />
                    )}
                </Stack>
              </Stack>
            </Box>
          );
        })}
      </Stack>

      {campaign.data_products.length > 0 && (
        <Stack spacing={0.5}>
          <Typography variant="subtitle2">Released data products</Typography>
          {campaign.data_products.map((product) => (
            <Stack
              key={product.id}
              direction="row"
              spacing={1}
              sx={{ alignItems: "center", flexWrap: "wrap" }}
            >
              <Typography variant="body2">
                <strong>{product.title}</strong>
                {product.archive_name && ` · ${product.archive_name}`}
                {product.instrument_name && ` · ${product.instrument_name}`}
              </Typography>
              {product.url && (
                <Link
                  href={product.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="body2"
                >
                  Archive link
                </Link>
              )}
              {product.doi && product.doi_url && (
                <Link
                  href={product.doi_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="body2"
                >
                  DOI: {product.doi}
                </Link>
              )}
              {product.download_url && (
                <Link
                  href={product.download_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="body2"
                >
                  Quick-look ({product.attachment_name})
                </Link>
              )}
            </Stack>
          ))}
        </Stack>
      )}

      {campaign.can_manage && (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap" }}>
          {!campaign.stopped_at && campaign.state === "pending" && (
            <Button
              size="small"
              primary
              disabled={isLoading}
              onClick={() =>
                submitDecision("approve", { dryRun: campaign.dry_run })
              }
            >
              Approve campaign
            </Button>
          )}
          {!campaign.stopped_at &&
            ["pending", "active"].includes(campaign.state) && (
              <Button
                size="small"
                secondary
                disabled={isLoading}
                onClick={() => submitDecision("stop")}
              >
                Stop campaign
              </Button>
            )}
          <Button
            size="small"
            secondary
            disabled={isLoading}
            onClick={() =>
              submitDecision(campaign.is_public ? "unpublish" : "publish", {
                dryRun: campaign.dry_run,
              })
            }
          >
            {campaign.is_public ? "Unpublish" : "Publish public page"}
          </Button>
        </Stack>
      )}
      <Dialog
        open={Boolean(adoptStep)}
        onClose={closeAdoptDialog}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>
          {adoptStep?.request_kind === "followup"
            ? `Link Existing Follow-Up Request to "${adoptStep.key}"`
            : `Link Existing Observation Plan to "${adoptStep?.key ?? ""}"`}
        </DialogTitle>
        <DialogContent dividers>
          {adoptStep &&
            (() => {
              const isFollowup = adoptStep.request_kind === "followup";
              const obsCandidates = !isFollowup
                ? (campaign.adoptable_observation_plans ?? []).filter(
                    (req) =>
                      adoptStep.instrument_id == null ||
                      req.instrument_id === adoptStep.instrument_id,
                  )
                : [];
              const fupCandidates = isFollowup
                ? (campaign.adoptable_followup_requests ?? []).filter(
                    (req) =>
                      adoptStep.instrument_id == null ||
                      req.instrument_id === adoptStep.instrument_id,
                  )
                : [];
              const hasSuggestions = isFollowup
                ? fupCandidates.length > 0
                : obsCandidates.length > 0;
              return (
                <Stack spacing={2} sx={{ pt: 0.5 }}>
                  <Alert severity="info" variant="outlined">
                    The campaign tracks this request and unlocks downstream
                    steps. Once approved, stopping the campaign or one of its
                    cancel rules also cancels the request at the facility.
                    {!isFollowup &&
                      adoptStep.auto_send &&
                      " If the plan is not in the queue yet, this step sends it."}
                  </Alert>
                  {hasSuggestions ? (
                    <TextField
                      select
                      size="small"
                      label={
                        isFollowup
                          ? "Matching follow-up requests on event sources"
                          : "Matching observation plans on this event"
                      }
                      value={adoptSelectedId}
                      onChange={(e) => {
                        setAdoptSelectedId(e.target.value);
                        setAdoptManualId("");
                      }}
                      fullWidth
                    >
                      {isFollowup
                        ? fupCandidates.map((req) => (
                            <MenuItem key={req.id} value={String(req.id)}>
                              #{req.id} · {req.obj_id} ·{" "}
                              {req.instrument_name || "Follow-up"} ·{" "}
                              {req.status}
                              {req.requester_username
                                ? ` (${req.requester_username})`
                                : ""}
                            </MenuItem>
                          ))
                        : obsCandidates.map((req) => (
                            <MenuItem key={req.id} value={String(req.id)}>
                              #{req.id} · {req.instrument_name || "Plan"}
                              {req.queue_name
                                ? ` (${req.queue_name})`
                                : ""} · {req.status}
                              {req.requester_username
                                ? ` · ${req.requester_username}`
                                : ""}
                            </MenuItem>
                          ))}
                    </TextField>
                  ) : (
                    <Typography variant="body2" color="text.secondary">
                      No unattached {adoptStep.instrument_name || "instrument"}{" "}
                      {isFollowup
                        ? "follow-up requests on cross-matched event sources"
                        : "observation plans on this event"}{" "}
                      were found automatically. You can still link a request by
                      ID below.
                    </Typography>
                  )}
                  <TextField
                    size="small"
                    type="number"
                    label={
                      isFollowup
                        ? "Or enter Follow-Up Request ID"
                        : "Or enter Observation Plan Request ID"
                    }
                    value={adoptManualId}
                    onChange={(e) => setAdoptManualId(e.target.value)}
                    helperText="Must use the same instrument as this step, belong to the same group and not already belong to another campaign step"
                    fullWidth
                  />
                </Stack>
              );
            })()}
        </DialogContent>
        <DialogActions>
          <Button secondary onClick={closeAdoptDialog}>
            Cancel
          </Button>
          <Button
            primary
            disabled={
              isLoading ||
              !adoptStep ||
              !(Number(adoptManualId || adoptSelectedId) > 0)
            }
            onClick={async () => {
              if (!adoptStep) return;
              const chosenId = Number(adoptManualId || adoptSelectedId);
              if (!(chosenId > 0)) return;
              const isFollowup = adoptStep.request_kind === "followup";
              const linked = await submitDecision("adopt_request", {
                step: adoptStep.key,
                ...(isFollowup
                  ? { followupRequestId: chosenId }
                  : { requestId: chosenId }),
              });
              if (linked) closeAdoptDialog();
            }}
          >
            Link to step
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
};

const Campaigns = ({ eventId }: { eventId: number }) => {
  const { data, isError, refetch } = useGetCampaignsQuery(eventId, {
    pollingInterval: 15_000,
  });

  if (isError) {
    return (
      <Alert severity="error">
        Could not load coordinated observing campaigns.
      </Alert>
    );
  }
  if (!data?.length) {
    return null;
  }

  return (
    <Paper
      elevation={0}
      sx={{
        p: 2,
        borderRadius: 3,
        border: 1,
        borderColor: "divider",
        bgcolor: (theme) =>
          theme.palette.mode === "light" ? "common.white" : "background.paper",
        boxShadow: "0 1px 2px rgba(16, 24, 40, 0.05)",
      }}
    >
      <Stack spacing={2} divider={<Divider flexItem />}>
        <Typography variant="h6">Coordinated observing campaigns</Typography>
        {data.map((campaign) => (
          <CampaignCardContent
            key={campaign.id}
            campaign={campaign}
            onMutated={refetch}
          />
        ))}
      </Stack>
    </Paper>
  );
};

export default Campaigns;
