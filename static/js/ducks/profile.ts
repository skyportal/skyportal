/**
 * User profile (the logged-in user's profile + preferences + tokens).
 *
 * RTK Query conversion of the old `FETCH_USER_PROFILE` duck. The endpoint is
 * injected into the central `skyportalApi`. `getProfile` provides the `Profile`
 * tag; the mutations (preferences, basic info, token create/update/delete)
 * invalidate it so the profile refetches after a change — matching the old
 * behaviour where these thunks triggered a profile refresh.
 *
 * The websocket `FETCH_USER_PROFILE` message is bridged to cache invalidation
 * via `invalidateOnMessage`.
 */
import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";

export interface ProfileLogin {
  id: number;
  provider: string;
  account?: string | null;
}

export interface Profile {
  id: number;
  username: string;
  first_name?: string | null;
  last_name?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  gravatar_url?: string;
  affiliations?: any[];
  bio?: string | null;
  oauth_uid?: string | null;
  is_bot?: boolean;
  created_at?: string;
  expiration_date?: string | null;
  streams?: any[];
  permissions: string[];
  acls: string[];
  roles: any[];
  preferences: Record<string, any>;
  tokens?: any[];
  logins?: ProfileLogin[];
  groupAdmissionRequests?: any[];
  is_anonymous?: boolean;
  isGroupAdmin?: boolean;
  [key: string]: any;
}

// Deep-merge `source` into `target` (an Immer draft), matching the backend's
// deep merge of preferences, so an optimistic update is correct without a
// refetch.
function deepMergePreferences(target: any, source: any) {
  for (const key of Object.keys(source)) {
    const val = source[key];
    if (
      val &&
      typeof val === "object" &&
      !Array.isArray(val) &&
      target[key] &&
      typeof target[key] === "object" &&
      !Array.isArray(target[key])
    ) {
      deepMergePreferences(target[key], val);
    } else {
      target[key] = val;
    }
  }
}

const WHOLESALE_PREFERENCE_KEYS = [
  "classificationShortcuts",
  "photometryButtons",
  "spectroscopyButtons",
  "quickSaveButtons",
] as const;

function applyPreferences(draft: any, preferences: any) {
  if (!preferences || typeof preferences !== "object") return;
  if (!draft.preferences) draft.preferences = {};
  deepMergePreferences(draft.preferences, preferences);
  // Replaced wholesale on the backend (profile.py) so deleted keys disappear
  // optimistically without waiting for a refetch.
  for (const key of WHOLESALE_PREFERENCE_KEYS) {
    if (key in preferences) {
      draft.preferences[key] = preferences[key];
    }
  }
  const properties = preferences?.notifications?.gcn_events?.properties;
  if (properties != null) {
    draft.preferences.notifications.gcn_events.properties = properties;
  }
}

export const profileApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getProfile: build.query<Profile, void>({
      query: () => "api/internal/profile",
      providesTags: ["Profile"],
    }),
    // Another user's profile, for admins managing their settings. The backend
    // leaves `tokens` empty here, since a token id is the bearer secret.
    getUserProfile: build.query<Profile, number | string>({
      query: (user_id) => `api/internal/profile/${user_id}`,
      providesTags: (_result, _error, user_id) => [
        { type: "UserProfile", id: user_id },
      ],
    }),
    updateUserPreferences: build.mutation<unknown, any>({
      query: (preferences) => ({
        url: "api/internal/profile",
        method: "PATCH",
        body: { preferences },
      }),
      invalidatesTags: (_result, _error, preferences) =>
        preferences &&
        ("newsFeed" in preferences || "newsFeedSignals" in preferences)
          ? ["PublicProfile", "NewsFeed"]
          : ["PublicProfile"],
      // Optimistically merge the new preferences into the cached profile instead
      // of invalidating "Profile": that blanket refetch re-renders the ~89
      // components reading the profile on every settings change, which churns
      // the dashboard. Revert if the request fails.
      async onQueryStarted(preferences, { dispatch, queryFulfilled }) {
        const patch = dispatch(
          profileApi.util.updateQueryData("getProfile", undefined, (draft) =>
            applyPreferences(draft, preferences),
          ),
        );
        try {
          await queryFulfilled;
        } catch {
          patch.undo();
        }
      },
    }),
    updateOtherUserPreferences: build.mutation<
      unknown,
      { user_id: number | string; preferences: any }
    >({
      query: ({ user_id, preferences }) => ({
        url: `api/internal/profile/${user_id}`,
        method: "PATCH",
        body: { preferences },
      }),
      // An earlier refetch still in flight can land on top of the merge below.
      invalidatesTags: (_result, _error, { user_id }) => [
        "PublicProfile",
        { type: "UserProfile", id: user_id },
      ],
      async onQueryStarted(
        { user_id, preferences },
        { dispatch, queryFulfilled },
      ) {
        const patch = dispatch(
          profileApi.util.updateQueryData("getUserProfile", user_id, (draft) =>
            applyPreferences(draft, preferences),
          ),
        );
        try {
          await queryFulfilled;
        } catch {
          patch.undo();
        }
      },
    }),
    updateBasicUserInfo: build.mutation<
      unknown,
      { formData: any; user_id?: number | string }
    >({
      query: ({ formData, user_id }) => ({
        url: `api/internal/profile${user_id ? `/${user_id}` : ""}`,
        method: "PATCH",
        body: formData,
      }),
      invalidatesTags: (_result, _error, { user_id }) =>
        user_id
          ? ["Profile", "PublicProfile", { type: "UserProfile", id: user_id }]
          : ["Profile", "PublicProfile"],
    }),
    createToken: build.mutation<unknown, any>({
      query: (form_data) => ({
        url: "api/internal/tokens",
        method: "POST",
        body: form_data,
      }),
      invalidatesTags: ["Profile"],
    }),
    updateToken: build.mutation<
      unknown,
      { tokenID: number | string; form_data: any }
    >({
      query: ({ tokenID, form_data }) => ({
        url: `api/internal/tokens/${tokenID}`,
        method: "PUT",
        body: form_data,
      }),
      invalidatesTags: ["Profile"],
    }),
    deleteToken: build.mutation<unknown, number | string>({
      query: (tokenID) => ({
        url: `api/internal/tokens/${tokenID}`,
        method: "DELETE",
      }),
      invalidatesTags: ["Profile"],
    }),
    createTelegramLink: build.mutation<{ url: string }, void>({
      query: () => ({ url: "api/internal/telegram_link", method: "POST" }),
    }),
    deleteLogin: build.mutation<unknown, number>({
      query: (loginID) => ({
        url: `api/internal/profile/logins/${loginID}`,
        method: "DELETE",
      }),
      invalidatesTags: ["Profile"],
    }),
  }),
});

// Websocket-driven invalidation: refresh the profile on FETCH_USER_PROFILE.
invalidateOnMessage("skyportal/FETCH_USER_PROFILE", () => ["Profile"]);

export const {
  useGetProfileQuery,
  useGetUserProfileQuery,
  useUpdateUserPreferencesMutation,
  useUpdateOtherUserPreferencesMutation,
  useUpdateBasicUserInfoMutation,
  useCreateTokenMutation,
  useUpdateTokenMutation,
  useDeleteTokenMutation,
  useCreateTelegramLinkMutation,
  useDeleteLoginMutation,
} = profileApi;

// True when the current request is served as the read-only anonymous account.
// Drives the login-vs-account UI (a logged-in "View only" user is NOT anonymous).
export const useIsAnonymous = (): boolean =>
  !!useGetProfileQuery().data?.is_anonymous;

// True for any user with no write ACLs (the anonymous account AND logged-in
// "View only" users). Use to hide write/action UI that isn't already gated on a
// specific ACL. Defaults to read-only while the profile is loading.
export const useIsReadOnly = (): boolean =>
  (useGetProfileQuery().data?.permissions?.length ?? 0) === 0;

// True when the user holds the given ACL. Mirrors the backend @permissions
// decorator, where "System admin" satisfies any ACL. Defaults to false while
// the profile is loading.
export const useHasPermission = (acl: string): boolean => {
  const permissions = useGetProfileQuery().data?.permissions;
  return (
    !!permissions &&
    (permissions.includes("System admin") || permissions.includes(acl))
  );
};
