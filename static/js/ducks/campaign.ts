import { skyportalApi } from "../api/skyportalApi";

export type QualityStatus = "pass" | "warn" | "fail";

export interface Campaign {
  id: number;
  group_id: number;
  plan_version: number;
  mode: "production" | "rehearsal";
  dry_run: boolean;
  state: string;
  stopped_at: string | null;
  stop_reason: string | null;
  can_manage: boolean;
  steps: {
    key: string;
    phase: string;
    request_kind: "observation_plan" | "followup";
    allocation_id: number;
    start_minute: number;
    end_minute: number;
    auto_send: boolean;
    require_approval: boolean;
    approval_timeout_minutes: number | null;
    counterpart: "candidate" | "confirmed" | null;
    check_observability: boolean;
    min_observed_fraction: number | null;
    require_quality_check: boolean;
    accepted_quality: ("pass" | "warn")[];
    context: {
      counterpart?: { obj_id: string };
      send_requested?: { by_id: number; at: string };
    } | null;
    start_after: string | null;
    fallback_for: string | null;
    cancel_if_observed: string | null;
    state: string;
    quality_state: QualityStatus | "pending" | null;
    approved_at: string | null;
    approval_requested_at: string | null;
    request_id: number | null;
    followup_request_id: number | null;
    message: string | null;
  }[];
}

export type CampaignDecisionAction =
  | "approve"
  | "stop"
  | "simulate_execution"
  | "approve_step"
  | "reject_step"
  | "send_step"
  | "record_quality";

export const { useGetCampaignsQuery, useDecideCampaignMutation } =
  skyportalApi.injectEndpoints({
    endpoints: (build) => ({
      getCampaigns: build.query<Campaign[], number>({
        query: (eventId) => `api/campaigns/event/${eventId}`,
      }),
      decideCampaign: build.mutation<
        unknown,
        {
          campaignId: number;
          action: CampaignDecisionAction;
          step?: string;
          outcome?: "observed" | "failed";
          quality_status?: QualityStatus;
        }
      >({
        query: ({ campaignId, action, step, outcome, quality_status }) => ({
          url: `api/campaigns/${campaignId}/decision`,
          method: "POST",
          body: {
            action,
            ...(step ? { step } : {}),
            ...(outcome ? { outcome } : {}),
            ...(quality_status ? { quality_status } : {}),
          },
        }),
      }),
    }),
  });
