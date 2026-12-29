import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";

export type SyncDataType =
  | "saved_sources"
  | "comments"
  | "filters"
  | "classifications"
  | "photometry"
  | "spectra";

export type SyncLinkDirection = "outgoing" | "incoming";

export type SyncLinkState =
  "pending_outgoing" | "pending_incoming" | "active" | "rejected" | "removed";

export interface GroupSyncLink {
  id: number;
  group_id: number;
  peer_instance_id: number;
  peer_instance_name: string | null;
  peer_instance_url: string | null;
  partner_group_id: number;
  partner_group_name: string | null;
  remote_link_id: number | null;
  direction: SyncLinkDirection;
  state: SyncLinkState;
  data_types: SyncDataType[];
  message: string | null;
  rejection_reason: string | null;
  bot_user_id: number | null;
  created_at: string | null;
  modified: string | null;
}

export interface GroupSyncLinkCreate {
  peer_instance_id: number;
  partner_group_id: number;
  partner_group_name?: string | null;
  data_types: SyncDataType[];
  message?: string | null;
}

const groupSyncLinksApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getGroupSyncLinks: build.query<GroupSyncLink[], number>({
      query: (groupId) => `api/groups/${groupId}/sync_links`,
      providesTags: ["GroupSyncLink"],
    }),
    createGroupSyncLink: build.mutation<
      { id: number },
      { groupId: number; body: GroupSyncLinkCreate }
    >({
      query: ({ groupId, body }) => ({
        url: `api/groups/${groupId}/sync_links`,
        method: "POST",
        body,
      }),
      invalidatesTags: ["GroupSyncLink"],
    }),
    deleteGroupSyncLink: build.mutation<
      void,
      { groupId: number; linkId: number }
    >({
      query: ({ groupId, linkId }) => ({
        url: `api/groups/${groupId}/sync_links/${linkId}`,
        method: "DELETE",
      }),
      invalidatesTags: ["GroupSyncLink"],
    }),
    acceptGroupSyncLink: build.mutation<
      void,
      { groupId: number; linkId: number }
    >({
      query: ({ groupId, linkId }) => ({
        url: `api/groups/${groupId}/sync_links/${linkId}/accept`,
        method: "POST",
      }),
      invalidatesTags: ["GroupSyncLink"],
    }),
    rejectGroupSyncLink: build.mutation<
      void,
      { groupId: number; linkId: number; reason?: string }
    >({
      query: ({ groupId, linkId, reason }) => ({
        url: `api/groups/${groupId}/sync_links/${linkId}/reject`,
        method: "POST",
        body: reason ? { reason } : {},
      }),
      invalidatesTags: ["GroupSyncLink"],
    }),
  }),
});

invalidateOnMessage("skyportal/REFRESH_SYNC_LINKS", () => ["GroupSyncLink"]);

export const {
  useGetGroupSyncLinksQuery,
  useCreateGroupSyncLinkMutation,
  useDeleteGroupSyncLinkMutation,
  useAcceptGroupSyncLinkMutation,
  useRejectGroupSyncLinkMutation,
} = groupSyncLinksApi;
