/**
 * Groups (the list of groups visible to the current user).
 *
 * RTK Query conversion of the old `FETCH_GROUPS` duck. The endpoint is injected
 * into the central `skyportalApi`. The backend returns
 * `{ user_groups, user_accessible_groups, all_groups }`; the query keeps the old
 * slice shape (`{ user, userAccessible, all }`) consumers expect. The various
 * group/group-user create/update/delete actions are mutations that invalidate
 * the `Group` tag so the list refetches.
 *
 * The websocket `skyportal/FETCH_GROUPS` message is bridged to cache
 * invalidation via `invalidateOnMessage`.
 */
import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";
import type { RouteData } from "../types/routeSchemaMap";

interface Group {
  id: number;
  name: string;
  [key: string]: unknown;
}

interface GroupsResult {
  user: Group[];
  userAccessible: Group[];
  all: Group[] | null;
}

export type BulkDataShareType = "spectra" | "photometry" | "photometric_series";

export interface BulkDataShareRequest {
  from_group_id: number;
  to_group_ids: number[];
  data_types: BulkDataShareType[];
  action?: "add" | "remove";
}

export interface BulkDataShareResult {
  action: "add" | "remove";
  counts: Record<string, number>;
}

interface GroupsResponse {
  user_groups: Group[];
  user_accessible_groups: Group[];
  all_groups: Group[] | null;
}

export const groupsApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getGroups: build.query<GroupsResult, void>({
      query: () => "api/groups?includeSingleUserGroups=true",
      transformResponse: (data: GroupsResponse) => ({
        user: data?.user_groups ?? [],
        userAccessible: data?.user_accessible_groups ?? [],
        all: data?.all_groups ?? null,
      }),
      providesTags: ["Group"],
    }),
    getSourceSaveGroups: build.query<Group[], void>({
      query: () => "api/groups?canSaveOnly=true&includeSingleUserGroups=true",
      transformResponse: (data: GroupsResponse) => data.user_accessible_groups,
      providesTags: ["Group"],
      extraOptions: { suppressErrorNotification: true },
    }),
    addNewGroup: build.mutation<unknown, Record<string, unknown>>({
      query: (form_data) => ({
        url: "api/groups",
        method: "POST",
        body: form_data,
      }),
      invalidatesTags: ["Group"],
    }),
    updateGroup: build.mutation<
      unknown,
      { group_id: number | string; form_data: Record<string, unknown> }
    >({
      query: ({ group_id, form_data }) => ({
        url: `api/groups/${group_id}`,
        method: "PUT",
        body: form_data,
      }),
      invalidatesTags: ["Group"],
    }),
    deleteGroup: build.mutation<unknown, number | string>({
      query: (group_id) => ({
        url: `api/groups/${group_id}`,
        method: "DELETE",
      }),
      invalidatesTags: ["Group"],
    }),
    addGroupUser: build.mutation<
      RouteData<"POST /api/groups/{group_id}/users">,
      {
        userID: number | string;
        admin: boolean;
        group_id: number | string;
        canSave: boolean;
        canSharePhotometry: boolean;
      }
    >({
      query: ({ userID, admin, group_id, canSave, canSharePhotometry }) => ({
        url: `api/groups/${group_id}/users`,
        method: "POST",
        body: { userID, admin, canSave, canSharePhotometry },
      }),
      invalidatesTags: ["Group"],
    }),
    addAllUsersFromGroups: build.mutation<
      RouteData<"POST /api/groups/{group_id}/usersFromGroups">,
      { toGroupID: number | string; fromGroupIDs: (number | string)[] }
    >({
      query: ({ toGroupID, fromGroupIDs }) => ({
        url: `api/groups/${toGroupID}/usersFromGroups`,
        method: "POST",
        body: { fromGroupIDs },
      }),
      invalidatesTags: ["Group"],
    }),
    updateGroupUser: build.mutation<
      RouteData<"PATCH /api/groups/{group_id}/users">,
      { groupID: number | string; params: Record<string, unknown> }
    >({
      query: ({ groupID, params }) => ({
        url: `api/groups/${groupID}/users`,
        method: "PATCH",
        body: params,
      }),
      invalidatesTags: ["Group"],
    }),
    deleteGroupUser: build.mutation<
      unknown,
      { userID: number | string; group_id: number | string }
    >({
      query: ({ userID, group_id }) => ({
        url: `api/groups/${group_id}/users/${userID}`,
        method: "DELETE",
        body: { userID, group_id },
      }),
      invalidatesTags: ["Group"],
    }),
    bulkShareGroupData: build.mutation<
      BulkDataShareResult,
      BulkDataShareRequest
    >({
      query: (body) => ({
        url: "api/data_sharing/bulk",
        method: "POST",
        body,
      }),
    }),
  }),
});

// Websocket-driven invalidation: refresh groups on skyportal/FETCH_GROUPS.
invalidateOnMessage("skyportal/FETCH_GROUPS", () => ["Group"]);

export const {
  useGetGroupsQuery,
  useGetSourceSaveGroupsQuery,
  useAddNewGroupMutation,
  useUpdateGroupMutation,
  useDeleteGroupMutation,
  useAddGroupUserMutation,
  useAddAllUsersFromGroupsMutation,
  useUpdateGroupUserMutation,
  useDeleteGroupUserMutation,
  useBulkShareGroupDataMutation,
} = groupsApi;
