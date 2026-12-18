import { skyportalApi } from "../api/skyportalApi";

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
    allocation_id: number;
    start_minute: number;
    end_minute: number;
    auto_send: boolean;
    counterpart: "candidate" | "confirmed" | null;
    check_observability: boolean;
    context: { counterpart?: { obj_id: string } } | null;
    start_after: string | null;
    fallback_for: string | null;
    cancel_if_observed: string | null;
    state: string;
    request_id: number | null;
    message: string | null;
  }[];
}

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
          action: "approve" | "stop" | "simulate_execution";
          step?: string;
          outcome?: "observed" | "failed";
        }
      >({
        query: ({ campaignId, action, step, outcome }) => ({
          url: `api/campaigns/${campaignId}/decision`,
          method: "POST",
          body: {
            action,
            ...(step ? { step } : {}),
            ...(outcome ? { outcome } : {}),
          },
        }),
      }),
    }),
  });
