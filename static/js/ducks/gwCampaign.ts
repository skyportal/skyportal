import { skyportalApi } from "../api/skyportalApi";

export interface GwCampaign {
  id: number;
  group_id: number;
  plan_version: number;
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
    start_after: string | null;
    fallback_for: string | null;
    cancel_if_observed: string | null;
    state: string;
    request_id: number | null;
    message: string | null;
  }[];
}

export const { useGetGwCampaignsQuery, useDecideGwCampaignMutation } =
  skyportalApi.injectEndpoints({
    endpoints: (build) => ({
      getGwCampaigns: build.query<GwCampaign[], number>({
        query: (eventId) => `api/gw_campaigns/event/${eventId}`,
      }),
      decideGwCampaign: build.mutation<
        unknown,
        { campaignId: number; action: "approve" | "stop" }
      >({
        query: ({ campaignId, action }) => ({
          url: `api/gw_campaigns/${campaignId}/decision`,
          method: "POST",
          body: { action },
        }),
      }),
    }),
  });
