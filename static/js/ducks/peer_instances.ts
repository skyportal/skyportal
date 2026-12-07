import { skyportalApi } from "../api/skyportalApi";

export interface PeerInstance {
  id: number;
  name: string;
  url: string;
  created_at: string | null;
  modified: string | null;
}

export interface PeerInstanceCreate {
  name: string;
  url: string;
  super_admin_token: string;
}

export interface PeerInstancePatch {
  name?: string;
  url?: string;
  super_admin_token?: string;
}

export interface PeerGroup {
  id: number;
  name: string;
  nickname?: string | null;
  single_user_group?: boolean;
}

const peerInstancesApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getPeerInstances: build.query<PeerInstance[], void>({
      query: () => "api/peer_instances",
      providesTags: ["PeerInstance"],
    }),
    getPeerInstance: build.query<PeerInstance, number>({
      query: (id) => `api/peer_instances/${id}`,
      providesTags: ["PeerInstance"],
    }),
    getPeerGroups: build.query<PeerGroup[], number>({
      query: (id) => `api/peer_instances/${id}/groups`,
    }),
    createPeerInstance: build.mutation<{ id: number }, PeerInstanceCreate>({
      query: (body) => ({ url: "api/peer_instances", method: "POST", body }),
      invalidatesTags: ["PeerInstance"],
    }),
    updatePeerInstance: build.mutation<
      void,
      { id: number; patch: PeerInstancePatch }
    >({
      query: ({ id, patch }) => ({
        url: `api/peer_instances/${id}`,
        method: "PATCH",
        body: patch,
      }),
      invalidatesTags: ["PeerInstance"],
    }),
    deletePeerInstance: build.mutation<void, number>({
      query: (id) => ({ url: `api/peer_instances/${id}`, method: "DELETE" }),
      invalidatesTags: ["PeerInstance"],
    }),
  }),
});

export const {
  useGetPeerInstancesQuery,
  useGetPeerInstanceQuery,
  useGetPeerGroupsQuery,
  useCreatePeerInstanceMutation,
  useUpdatePeerInstanceMutation,
  useDeletePeerInstanceMutation,
} = peerInstancesApi;
