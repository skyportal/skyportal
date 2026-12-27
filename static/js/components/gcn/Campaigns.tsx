import { useState } from "react";

import Alert from "@mui/material/Alert";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import {
  type Campaign,
  type CampaignDecisionAction,
  NOTIFY_ON_OPTIONS,
  type NotifyOn,
  type QualityStatus,
  useDecideCampaignMutation,
  useDeleteCampaignPlanSubscriptionMutation,
  useGetCampaignsQuery,
  useUpdateCampaignPlanSubscriptionMutation,
} from "../../ducks/campaign";
import Button from "../Button";
import Paper from "../Paper";
import SegmentedControl from "../SegmentedControl";
import CampaignFlowGraph from "./CampaignFlowGraph";

const showState = (state: string) => state.replaceAll("_", " ");

const qualityChipColor = (
  qualityState: string,
): "success" | "warning" | "error" | "default" => {
  if (qualityState === "pass") return "success";
  if (qualityState === "warn") return "warning";
  if (qualityState === "fail") return "error";
  return "default";
};

const Campaigns = ({ eventId }: { eventId: number }) => {
  const { data, isError, refetch } = useGetCampaignsQuery(eventId, {
    pollingInterval: 15_000,
  });
  const [decide, { isLoading }] = useDecideCampaignMutation();
  const [updateSubscription] = useUpdateCampaignPlanSubscriptionMutation();
  const [deleteSubscription] = useDeleteCampaignPlanSubscriptionMutation();
  const [selectedStep, setSelectedStep] = useState<Record<number, string>>({});
  const [adoptTarget, setAdoptTarget] = useState<{
    campaign: Campaign;
    step: Campaign["steps"][number];
  } | null>(null);
  const [adoptSelectedId, setAdoptSelectedId] = useState<string>("");
  const [adoptManualId, setAdoptManualId] = useState<string>("");

  const openAdoptDialog = (
    campaign: Campaign,
    step: Campaign["steps"][number],
  ) => {
    const candidates =
      step.request_kind === "followup"
        ? (campaign.adoptable_followup_requests ?? []).filter(
            (req) =>
              step.instrument_id == null ||
              req.instrument_id === step.instrument_id,
          )
        : (campaign.adoptable_observation_plans ?? []).filter(
            (req) =>
              step.instrument_id == null ||
              req.instrument_id === step.instrument_id,
          );
    setAdoptTarget({ campaign, step });
    setAdoptSelectedId(candidates[0] ? String(candidates[0].id) : "");
    setAdoptManualId("");
  };

  const closeAdoptDialog = () => {
    setAdoptTarget(null);
    setAdoptSelectedId("");
    setAdoptManualId("");
  };

  const updateNotifyPreference = async (
    planId: number,
    nextValue: NotifyOn,
  ) => {
    if (nextValue === "off") {
      const result = await deleteSubscription(planId);
      if ("data" in result) refetch();
    } else {
      const result = await updateSubscription({ planId, notify_on: nextValue });
      if ("data" in result) refetch();
    }
  };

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

  const submitDecision = async (
    campaignId: number,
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
      campaignId,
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
    refetch();
    return true;
  };

  return (
    <Paper>
      <Stack spacing={2}>
        <Typography variant="h6">Coordinated observing campaigns</Typography>
        {data.map((campaign) => (
          <Stack key={campaign.id} spacing={1}>
            <Stack
              direction="row"
              spacing={1}
              sx={{ alignItems: "center", flexWrap: "wrap" }}
            >
              <Typography variant="subtitle1">
                Group {campaign.group_id}
                {campaign.plan_key === "default"
                  ? ""
                  : ` · ${campaign.plan_key}`}{" "}
                · Plan version {campaign.plan_version} ·{" "}
                {showState(campaign.state)}
              </Typography>
              {campaign.mode === "rehearsal" && (
                <Chip
                  size="small"
                  color="warning"
                  label={campaign.dry_run ? "Rehearsal (dry run)" : "Rehearsal"}
                />
              )}
              {campaign.is_public && (
                <Chip size="small" color="info" label="Public" />
              )}
              {campaign.public_url && (
                <Link
                  href={campaign.public_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="body2"
                >
                  Public campaign page
                </Link>
              )}
              {campaign.public_event_url && (
                <Link
                  href={campaign.public_event_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  variant="body2"
                >
                  Public event page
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
                  value={campaign.my_notification_subscription ?? "off"}
                  options={NOTIFY_ON_OPTIONS}
                  onChange={(value) =>
                    updateNotifyPreference(campaign.plan_id, value)
                  }
                />
              </Stack>
            </Stack>
            {campaign.stop_reason && (
              <Typography variant="body2">{campaign.stop_reason}</Typography>
            )}
            <CampaignFlowGraph
              campaignId={campaign.id}
              steps={campaign.steps}
              selectedStepKey={selectedStep[campaign.id] ?? null}
              onSelectStep={(stepKey) => {
                setSelectedStep((prev) => ({
                  ...prev,
                  [campaign.id]: stepKey,
                }));
                document
                  .getElementById(`campaign-${campaign.id}-step-${stepKey}`)
                  ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
              }}
            />
            {campaign.steps.map((step) => (
              <Stack
                key={step.key}
                id={`campaign-${campaign.id}-step-${step.key}`}
                spacing={0.25}
                sx={
                  selectedStep[campaign.id] === step.key
                    ? {
                        p: 1,
                        borderRadius: 1,
                        bgcolor: "action.selected",
                      }
                    : undefined
                }
              >
                <Stack
                  direction="row"
                  spacing={1}
                  sx={{ alignItems: "center", flexWrap: "wrap" }}
                >
                  <Typography variant="body2">
                    <strong>{step.key}</strong> · {step.phase} ·{" "}
                    {step.request_kind === "followup"
                      ? "Follow-up"
                      : "Obs plan"}{" "}
                    ·{" "}
                    {step.instrument_name || `Allocation ${step.allocation_id}`}{" "}
                    · {showState(step.state)}
                    {step.request_id && ` · Plan ${step.request_id}`}
                    {step.followup_request_id &&
                      ` · Request ${step.followup_request_id}`}
                  </Typography>
                  {step.context?.adopted_request && (
                    <Chip
                      size="small"
                      variant="outlined"
                      color="info"
                      label="Adopted"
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
                <Typography variant="caption" color="text.secondary">
                  T0 + {step.start_minute}–{step.end_minute} min
                  {step.auto_send && " · Automatic facility submission"}
                  {step.require_approval && " · Trigger advocate approval"}
                  {step.approval_timeout_minutes &&
                    ` (${step.approval_timeout_minutes}m timeout)`}
                  {step.counterpart &&
                    ` · ${
                      step.counterpart === "confirmed"
                        ? "Confirmed counterpart"
                        : "Broker candidate"
                    } required`}
                  {step.context?.counterpart &&
                    ` · Target ${step.context.counterpart.obj_id}`}
                  {step.check_observability && " · Observability check"}
                  {step.require_quality_check && " · Quality gate"}
                  {step.start_after && ` · After ${step.start_after} observes`}
                  {step.fallback_for && ` · Fallback for ${step.fallback_for}`}
                  {step.cancel_if_observed &&
                    ` · Cancel if ${step.cancel_if_observed} observes`}
                </Typography>
                {step.message && (
                  <Typography variant="caption">{step.message}</Typography>
                )}
                {campaign.can_manage &&
                  !campaign.stopped_at &&
                  ["pending", "active"].includes(campaign.state) &&
                  !step.request_id &&
                  !step.followup_request_id &&
                  ["waiting", "awaiting_approval", "expired"].includes(
                    step.state,
                  ) && (
                    <Stack direction="row" spacing={1} sx={{ pt: 0.25 }}>
                      <Button
                        size="small"
                        disabled={isLoading}
                        onClick={() => openAdoptDialog(campaign, step)}
                      >
                        {step.request_kind === "followup"
                          ? "Link existing follow-up"
                          : "Link existing plan"}
                      </Button>
                    </Stack>
                  )}
                {campaign.can_manage &&
                  !campaign.stopped_at &&
                  ["pending", "active"].includes(campaign.state) &&
                  !["sending", "canceling"].includes(step.state) &&
                  Boolean(step.context?.adopted_request) && (
                    <Stack direction="row" spacing={1} sx={{ pt: 0.25 }}>
                      <Button
                        size="small"
                        disabled={isLoading}
                        onClick={() =>
                          submitDecision(campaign.id, "detach_request", {
                            step: step.key,
                          })
                        }
                      >
                        Detach adopted request
                      </Button>
                    </Stack>
                  )}
                {campaign.can_manage &&
                  campaign.state === "active" &&
                  !campaign.stopped_at &&
                  step.state === "awaiting_approval" && (
                    <Stack direction="row" spacing={1}>
                      <Button
                        size="small"
                        disabled={isLoading}
                        onClick={() =>
                          submitDecision(campaign.id, "approve_step", {
                            step: step.key,
                          })
                        }
                      >
                        Approve step
                      </Button>
                      <Button
                        size="small"
                        disabled={isLoading}
                        onClick={() =>
                          submitDecision(campaign.id, "reject_step", {
                            step: step.key,
                          })
                        }
                      >
                        Reject step
                      </Button>
                    </Stack>
                  )}
                {campaign.can_manage &&
                  campaign.state === "active" &&
                  !campaign.stopped_at &&
                  step.request_kind === "followup" &&
                  step.state === "planned" && (
                    <Stack direction="row" spacing={1}>
                      <Button
                        size="small"
                        disabled={
                          isLoading || Boolean(step.context?.send_requested)
                        }
                        onClick={() =>
                          submitDecision(campaign.id, "send_step", {
                            step: step.key,
                          })
                        }
                      >
                        Send request
                      </Button>
                    </Stack>
                  )}
                {campaign.can_manage &&
                  campaign.mode === "rehearsal" &&
                  campaign.state === "active" &&
                  !campaign.stopped_at &&
                  (step.state === "planned" ||
                    (campaign.dry_run && step.state === "queued")) && (
                    <Stack direction="row" spacing={1}>
                      <Button
                        size="small"
                        disabled={isLoading}
                        onClick={() =>
                          submitDecision(campaign.id, "simulate_execution", {
                            step: step.key,
                            outcome: "observed",
                          })
                        }
                      >
                        Simulate observed
                      </Button>
                      <Button
                        size="small"
                        disabled={isLoading}
                        onClick={() =>
                          submitDecision(campaign.id, "simulate_execution", {
                            step: step.key,
                            outcome: "failed",
                          })
                        }
                      >
                        Simulate failed
                      </Button>
                    </Stack>
                  )}
                {campaign.can_manage &&
                  step.state === "observed" &&
                  (step.require_quality_check ||
                    step.quality_state === "pending") && (
                    <Stack direction="row" spacing={1}>
                      {(["pass", "warn", "fail"] as const).map((status) => (
                        <Button
                          key={status}
                          size="small"
                          disabled={isLoading}
                          onClick={() =>
                            submitDecision(campaign.id, "record_quality", {
                              step: step.key,
                              qualityStatus: status,
                            })
                          }
                        >
                          Quality: {status}
                        </Button>
                      ))}
                    </Stack>
                  )}
              </Stack>
            ))}
            {campaign.data_products.length > 0 && (
              <Stack spacing={0.5}>
                <Typography variant="subtitle2">
                  Released data products
                </Typography>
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
                      {product.instrument_name &&
                        ` · ${product.instrument_name}`}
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
              <Stack direction="row" spacing={1} sx={{ flexWrap: "wrap" }}>
                {!campaign.stopped_at && campaign.state === "pending" && (
                  <Button
                    size="small"
                    disabled={isLoading}
                    onClick={() =>
                      submitDecision(campaign.id, "approve", {
                        dryRun: campaign.dry_run,
                      })
                    }
                  >
                    Approve campaign
                  </Button>
                )}
                {!campaign.stopped_at &&
                  ["pending", "active"].includes(campaign.state) && (
                    <Button
                      size="small"
                      disabled={isLoading}
                      onClick={() => submitDecision(campaign.id, "stop")}
                    >
                      Stop campaign
                    </Button>
                  )}
                <Button
                  size="small"
                  disabled={isLoading}
                  onClick={() =>
                    submitDecision(
                      campaign.id,
                      campaign.is_public ? "unpublish" : "publish",
                      { dryRun: campaign.dry_run },
                    )
                  }
                >
                  {campaign.is_public ? "Unpublish" : "Publish public page"}
                </Button>
              </Stack>
            )}
          </Stack>
        ))}
      </Stack>
      <Dialog
        open={Boolean(adoptTarget)}
        onClose={closeAdoptDialog}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>
          {adoptTarget?.step.request_kind === "followup"
            ? `Link Existing Follow-Up Request to "${adoptTarget.step.key}"`
            : `Link Existing Observation Plan to "${
                adoptTarget?.step.key ?? ""
              }"`}
        </DialogTitle>
        <DialogContent dividers>
          {adoptTarget &&
            (() => {
              const isFollowup = adoptTarget.step.request_kind === "followup";
              const obsCandidates = !isFollowup
                ? (
                    adoptTarget.campaign.adoptable_observation_plans ?? []
                  ).filter(
                    (req) =>
                      adoptTarget.step.instrument_id == null ||
                      req.instrument_id === adoptTarget.step.instrument_id,
                  )
                : [];
              const fupCandidates = isFollowup
                ? (
                    adoptTarget.campaign.adoptable_followup_requests ?? []
                  ).filter(
                    (req) =>
                      adoptTarget.step.instrument_id == null ||
                      req.instrument_id === adoptTarget.step.instrument_id,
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
                      adoptTarget.step.auto_send &&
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
                      No unattached{" "}
                      {adoptTarget.step.instrument_name || "instrument"}{" "}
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
                    helperText="Must use the same instrument as this step and not already belong to another campaign step"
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
              !adoptTarget ||
              !(Number(adoptManualId || adoptSelectedId) > 0)
            }
            onClick={async () => {
              if (!adoptTarget) return;
              const chosenId = Number(adoptManualId || adoptSelectedId);
              if (!(chosenId > 0)) return;
              const isFollowup = adoptTarget.step.request_kind === "followup";
              const linked = await submitDecision(
                adoptTarget.campaign.id,
                "adopt_request",
                {
                  step: adoptTarget.step.key,
                  ...(isFollowup
                    ? { followupRequestId: chosenId }
                    : { requestId: chosenId }),
                },
              );
              if (linked) closeAdoptDialog();
            }}
          >
            Link to step
          </Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
};

export default Campaigns;
