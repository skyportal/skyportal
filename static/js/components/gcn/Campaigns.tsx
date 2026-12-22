import Alert from "@mui/material/Alert";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import {
  useDecideCampaignMutation,
  useGetCampaignsQuery,
} from "../../ducks/campaign";
import Button from "../Button";
import Paper from "../Paper";

const showState = (state: string) => state.replaceAll("_", " ");

const Campaigns = ({ eventId }: { eventId: number }) => {
  const { data, isError, refetch } = useGetCampaignsQuery(eventId, {
    pollingInterval: 15_000,
  });
  const [decide, { isLoading }] = useDecideCampaignMutation();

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
    action: "approve" | "stop" | "simulate_execution",
    options?: {
      dryRun?: boolean;
      step?: string;
      outcome?: "observed" | "failed";
    },
  ) => {
    if (
      action === "approve" &&
      !window.confirm(
        options?.dryRun
          ? "Approve this rehearsal campaign? Dry-run steps will simulate dispatch without contacting facilities."
          : "Approve follow-up for this campaign, including automatic facility submissions shown below?",
      )
    ) {
      return;
    }
    const result = await decide({
      campaignId,
      action,
      ...(options?.step ? { step: options.step } : {}),
      ...(options?.outcome ? { outcome: options.outcome } : {}),
    });
    if ("data" in result) {
      refetch();
    }
  };

  return (
    <Paper>
      <Stack spacing={2}>
        <Typography variant="h6">Coordinated observing campaigns</Typography>
        {data.map((campaign) => (
          <Stack key={campaign.id} spacing={1}>
            <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
              <Typography variant="subtitle1">
                Group {campaign.group_id} · Plan version {campaign.plan_version}{" "}
                · {showState(campaign.state)}
              </Typography>
              {campaign.mode === "rehearsal" && (
                <Chip
                  size="small"
                  color="warning"
                  label={campaign.dry_run ? "Rehearsal (dry run)" : "Rehearsal"}
                />
              )}
            </Stack>
            {campaign.stop_reason && (
              <Typography variant="body2">{campaign.stop_reason}</Typography>
            )}
            {campaign.steps.map((step) => (
              <Stack key={step.key} spacing={0.25}>
                <Typography variant="body2">
                  <strong>{step.key}</strong> · {step.phase} · Allocation{" "}
                  {step.allocation_id} · {showState(step.state)}
                  {step.request_id && ` · Request ${step.request_id}`}
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  T0 + {step.start_minute}–{step.end_minute} min
                  {step.auto_send && " · Automatic facility submission"}
                  {step.counterpart &&
                    ` · ${step.counterpart === "confirmed" ? "Confirmed counterpart" : "Broker candidate"} required`}
                  {step.context?.counterpart &&
                    ` · Target ${step.context.counterpart.obj_id}`}
                  {step.check_observability && " · Observability check"}
                  {step.start_after && ` · After ${step.start_after} observes`}
                  {step.fallback_for && ` · Fallback for ${step.fallback_for}`}
                  {step.cancel_if_observed &&
                    ` · Cancel if ${step.cancel_if_observed} observes`}
                </Typography>
                {step.message && (
                  <Typography variant="caption">{step.message}</Typography>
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
              </Stack>
            ))}
            {campaign.can_manage && !campaign.stopped_at && (
              <Stack direction="row" spacing={1}>
                {campaign.state === "pending" && (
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
                {["pending", "active"].includes(campaign.state) && (
                  <Button
                    size="small"
                    disabled={isLoading}
                    onClick={() => submitDecision(campaign.id, "stop")}
                  >
                    Stop campaign
                  </Button>
                )}
              </Stack>
            )}
          </Stack>
        ))}
      </Stack>
    </Paper>
  );
};

export default Campaigns;
