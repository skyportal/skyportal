import { skyportalApi } from "../api/skyportalApi";

export type QualityStatus = "pass" | "warn" | "fail";
export type NotificationOutcome = "pass" | "fail" | "both";

export interface CampaignDataProduct {
  id: number;
  campaign_id: number;
  step_id: number | null;
  step_key: string | null;
  instrument_id: number | null;
  instrument_name: string | null;
  product_type: "archive_link" | "quicklook_hosted";
  title: string;
  url: string | null;
  doi: string | null;
  doi_url: string | null;
  archive_name: string | null;
  facility_credit: string | null;
  released_at: string | null;
  attachment_name: string | null;
  download_url: string | null;
  meta: Record<string, unknown> | null;
}

export interface Campaign {
  id: number;
  plan_id: number;
  group_id: number;
  plan_version: number;
  mode: "production" | "rehearsal";
  dry_run: boolean;
  is_public: boolean;
  public_url: string | null;
  public_event_url: string | null;
  my_notification_subscription?: NotificationOutcome | null;
  data_products: CampaignDataProduct[];
  state: string;
  stopped_at: string | null;
  stop_reason: string | null;
  can_manage: boolean;
  steps: {
    key: string;
    phase: string;
    request_kind: "observation_plan" | "followup";
    allocation_id: number;
    instrument_name?: string | null;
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
  | "record_quality"
  | "publish"
  | "unpublish";

export const {
  useGetCampaignsQuery,
  useDecideCampaignMutation,
  useUpdateCampaignPlanSubscriptionMutation,
  useDeleteCampaignPlanSubscriptionMutation,
} = skyportalApi.injectEndpoints({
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
    updateCampaignPlanSubscription: build.mutation<
      { plan_id: number; notify_on: NotificationOutcome },
      { planId: number; notify_on: NotificationOutcome }
    >({
      query: ({ planId, notify_on }) => ({
        url: `api/campaign_plans/${planId}/subscriptions`,
        method: "PUT",
        body: { notify_on },
      }),
    }),
    deleteCampaignPlanSubscription: build.mutation<
      { plan_id: number; notify_on: null },
      number
    >({
      query: (planId) => ({
        url: `api/campaign_plans/${planId}/subscriptions`,
        method: "DELETE",
      }),
    }),
  }),
});
