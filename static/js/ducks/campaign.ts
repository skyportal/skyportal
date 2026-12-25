import { skyportalApi } from "../api/skyportalApi";

export type QualityStatus = "pass" | "warn" | "fail";
export type NotificationOutcome = "pass" | "fail" | "both";
export type NotifyOn = NotificationOutcome | "off";

export const NOTIFY_ON_OPTIONS: { value: NotifyOn; label: string }[] = [
  { value: "off", label: "Off" },
  { value: "pass", label: "Pass" },
  { value: "fail", label: "Fail" },
  { value: "both", label: "Both" },
];

export interface CampaignPlanSubscriptionSummary {
  plan_id: number;
  group_id: number;
  group_name: string;
  trigger_type: string;
  mode: "production" | "rehearsal";
  plan_key: string;
  version: number;
  enabled: boolean;
  notify_on: NotificationOutcome | null;
}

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

export interface AdoptableObservationPlan {
  id: number;
  allocation_id: number;
  instrument_id: number;
  instrument_name: string | null;
  status: string;
  queue_name: string | null;
  requester_username?: string | null;
  created_at: string | null;
}

export interface AdoptableFollowupRequest {
  id: number;
  obj_id: string;
  allocation_id: number;
  instrument_id: number;
  instrument_name: string | null;
  status: string;
  requester_username?: string | null;
  created_at: string | null;
}

export interface Campaign {
  id: number;
  plan_id: number;
  group_id: number;
  plan_key: string;
  plan_version: number;
  mode: "production" | "rehearsal";
  dry_run: boolean;
  is_public: boolean;
  public_url: string | null;
  public_event_url: string | null;
  my_notification_subscription?: NotificationOutcome | null;
  data_products: CampaignDataProduct[];
  adoptable_observation_plans?: AdoptableObservationPlan[];
  adoptable_followup_requests?: AdoptableFollowupRequest[];
  state: string;
  stopped_at: string | null;
  stop_reason: string | null;
  can_manage: boolean;
  steps: {
    key: string;
    phase: string;
    request_kind: "observation_plan" | "followup";
    allocation_id: number;
    instrument_id?: number | null;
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
      adopted_request?: {
        request_id?: number;
        followup_request_id?: number;
        by_id: number;
        at: string;
      };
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
  | "adopt_request"
  | "detach_request"
  | "record_quality"
  | "publish"
  | "unpublish";

export const {
  useGetCampaignsQuery,
  useDecideCampaignMutation,
  useCreateCampaignPlanFromDefaultMutation,
  useGetCampaignPlanSubscriptionsQuery,
  useUpdateCampaignPlanSubscriptionMutation,
  useDeleteCampaignPlanSubscriptionMutation,
} = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getCampaigns: build.query<Campaign[], number>({
      query: (eventId) => `api/campaigns/event/${eventId}`,
      providesTags: ["CampaignPlanSubscription"],
    }),
    getCampaignPlanSubscriptions: build.query<
      CampaignPlanSubscriptionSummary[],
      number | void
    >({
      query: (userId) =>
        userId != null
          ? `api/campaign_plans/subscriptions?user_id=${userId}`
          : "api/campaign_plans/subscriptions",
      providesTags: ["CampaignPlanSubscription"],
    }),
    decideCampaign: build.mutation<
      unknown,
      {
        campaignId: number;
        action: CampaignDecisionAction;
        step?: string;
        request_id?: number;
        followup_request_id?: number;
        outcome?: "observed" | "failed";
        quality_status?: QualityStatus;
      }
    >({
      query: ({
        campaignId,
        action,
        step,
        request_id,
        followup_request_id,
        outcome,
        quality_status,
      }) => ({
        url: `api/campaigns/${campaignId}/decision`,
        method: "POST",
        body: {
          action,
          ...(step ? { step } : {}),
          ...(request_id != null ? { request_id } : {}),
          ...(followup_request_id != null ? { followup_request_id } : {}),
          ...(outcome ? { outcome } : {}),
          ...(quality_status ? { quality_status } : {}),
        },
      }),
      invalidatesTags: ["CampaignPlanSubscription"],
    }),
    createCampaignPlanFromDefault: build.mutation<
      { id: number; plan_key: string; version: number; mode: string },
      {
        groupId: number;
        default_observation_plan_id: number;
        plan_key?: string;
        trigger_type?: "gw" | "neutrino";
        mode?: "production" | "rehearsal";
        dry_run?: boolean;
        phase?: string;
        start_minute?: number;
        end_minute?: number;
        auto_send?: boolean;
      }
    >({
      query: ({ groupId, ...body }) => ({
        url: `api/campaign_plans/${groupId}/from_default`,
        method: "POST",
        body,
      }),
      invalidatesTags: ["CampaignPlanSubscription"],
    }),
    updateCampaignPlanSubscription: build.mutation<
      { plan_id: number; notify_on: NotificationOutcome },
      {
        planId: number;
        notify_on: NotificationOutcome;
        userId?: number | undefined;
      }
    >({
      query: ({ planId, notify_on, userId }) => ({
        url:
          userId != null
            ? `api/campaign_plans/${planId}/subscriptions?user_id=${userId}`
            : `api/campaign_plans/${planId}/subscriptions`,
        method: "PUT",
        body: { notify_on },
      }),
      invalidatesTags: ["CampaignPlanSubscription"],
    }),
    deleteCampaignPlanSubscription: build.mutation<
      { plan_id: number; notify_on: null },
      number | { planId: number; userId?: number | undefined }
    >({
      query: (arg) => {
        const planId = typeof arg === "number" ? arg : arg.planId;
        const userId = typeof arg === "number" ? undefined : arg.userId;
        return {
          url:
            userId != null
              ? `api/campaign_plans/${planId}/subscriptions?user_id=${userId}`
              : `api/campaign_plans/${planId}/subscriptions`,
          method: "DELETE",
        };
      },
      invalidatesTags: ["CampaignPlanSubscription"],
    }),
  }),
});
