import { skyportalApi } from "../api/skyportalApi";

export type QualityStatus = "pass" | "warn" | "fail";
export type NotificationOutcome = "pass" | "notify" | "fail" | "both";
export type CampaignDecisionMode = "execute" | "advisory" | "notify_only";
export type NotifyOn = NotificationOutcome | "off";

export const NOTIFY_ON_OPTIONS: { value: NotifyOn; label: string }[] = [
  { value: "off", label: "Off" },
  { value: "pass", label: "Pass" },
  { value: "fail", label: "Fail" },
  { value: "both", label: "Both" },
];

export const ADVISORY_NOTIFY_ON_OPTIONS: { value: NotifyOn; label: string }[] =
  [
    { value: "off", label: "Off" },
    { value: "notify", label: "Notify" },
    { value: "fail", label: "Fail" },
    { value: "both", label: "All" },
  ];

export const notifyOnOptionsForPlan = (
  decisionMode?: CampaignDecisionMode | null,
) =>
  decisionMode === "advisory" || decisionMode === "notify_only"
    ? ADVISORY_NOTIFY_ON_OPTIONS
    : NOTIFY_ON_OPTIONS;

export const normalizeNotifyOnForPlan = (
  value: NotificationOutcome | null | undefined,
  decisionMode?: CampaignDecisionMode | null,
): NotifyOn => {
  if (!value) return "off";
  const isAdvisory =
    decisionMode === "advisory" || decisionMode === "notify_only";
  if (isAdvisory && value === "pass") return "notify";
  if (!isAdvisory && value === "notify") return "pass";
  return value;
};

export const formatDecisionMode = (
  decisionMode?: CampaignDecisionMode | null,
): string | null => {
  if (decisionMode === "advisory") return "Advisory";
  if (decisionMode === "notify_only") return "Notify only";
  return null;
};

export interface CampaignPlanSubscriptionSummary {
  plan_id: number;
  group_id: number;
  group_name: string;
  trigger_type: string;
  mode: "production" | "rehearsal";
  plan_key: string;
  version: number;
  enabled: boolean;
  decision_mode?: CampaignDecisionMode;
  dry_run?: boolean;
  step_count?: number;
  criteria?: Record<string, unknown>;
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

export interface CampaignSurveySimResult {
  backend?: string;
  analysis_id?: number;
  survey_efficiency_id?: number;
  request_id?: number | null;
  status?: string;
  message?: string;
  efficiency?: number | null;
  n_simulated?: number | null;
  n_in_covered?: number | null;
  n_detected?: number | null;
  prob_2d?: number | null;
  prob_3d?: number | null;
  area_deg2?: number | null;
  n_observations?: number | null;
  populations?: string[];
  queued_at?: string;
  completed_at?: string;
}

export interface CampaignStepFollowup {
  id: number;
  obj_id: string;
  followup_request_id: number | null;
  state: string;
  status: string | null;
  message: string | null;
}

export interface Campaign {
  id: number;
  plan_id: number;
  group_id: number;
  group_name?: string | null;
  event_id?: number;
  event_dateobs?: string | null;
  event_aliases?: string[];
  trigger_type?: string;
  created_at?: string | null;
  plan_key: string;
  plan_version: number;
  mode: "production" | "rehearsal";
  decision_mode?: CampaignDecisionMode;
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
    counterpart: "candidate" | "saved" | "confirmed" | null;
    max_candidates?: number;
    candidate_ranking?: "most_recent" | "skymap_probability" | "brightest";
    cancel_on_confirmed_counterpart?: boolean;
    followups?: CampaignStepFollowup[];
    check_observability: boolean;
    min_observed_fraction: number | null;
    require_quality_check: boolean;
    accepted_quality: ("pass" | "warn")[];
    context: {
      counterpart?: { obj_id: string };
      candidates?: string[];
      send_requested?: { by_id: number; at: string };
      adopted_request?: {
        request_id?: number;
        followup_request_id?: number;
        by_id: number;
        at: string;
      };
      survey_sim?: {
        planned?: CampaignSurveySimResult;
        observed?: CampaignSurveySimResult;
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
  useGetAllCampaignsQuery,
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
    getAllCampaigns: build.query<
      Campaign[],
      { state?: string; trigger_type?: string } | void
    >({
      query: (params) =>
        params ? { url: "api/campaigns", params } : "api/campaigns",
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
