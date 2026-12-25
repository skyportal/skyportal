/**
 * Users.
 *
 * RTK Query conversion of the old `FETCH_USER` / `FETCH_USERS` / `PATCH_USER`
 * duck. Endpoints are injected into the central `skyportalApi`. `getUsers`
 * preserves the old slice shape (`{ users, totalMatches }`);
 * `getUserPublicProfile` fetches the profile a user shares with others.
 * `patchUser` is a mutation that invalidates the `User` tag.
 *
 * The websocket `FETCH_USERS` message is bridged to cache invalidation via
 * `invalidateOnMessage`.
 */
import { buildQueryString } from "../API";
import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";

export interface User {
  id: number;
  username: string;
  [key: string]: unknown;
}

export interface PublicProfile {
  id: number;
  username: string;
  first_name: string | null;
  last_name: string | null;
  gravatar_url: string;
  is_bot: boolean;
  created_at: string;
  affiliations?: string[];
  bio?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  roles?: string[];
  groups?: string[];
}

export type ActivityKind =
  | "sources_saved"
  | "comments"
  | "classifications"
  | "annotations"
  | "spectra"
  | "followup_requests"
  | "gcn_events"
  | "gcn_extractions"
  | "tns_astronotes";

export interface ActivityThumbnail {
  type: string;
  public_url: string;
  is_grayscale: boolean | null;
}

export interface ActivitySavedGroup {
  id: number;
  name: string;
}

export interface ActivityAuthor {
  id: number;
  username: string;
  first_name: string | null;
  last_name: string | null;
  gravatar_url: string;
  is_bot: boolean;
}

export interface ActivityGcnExtractionSummary {
  event_name: string | null;
  subject: string | null;
  n_photometry: number;
  n_detections: number;
  bandpasses: string[];
  redshift: number | null;
  classification: string | null;
  ra: number | null;
  dec: number | null;
  n_references: number;
}

export interface ActivityGcnNote {
  id: number;
  origin: string;
  circular_id: number | null;
  created_at: string;
  summary: ActivityGcnExtractionSummary;
}

export interface ActivityGcn {
  dateobs: string;
  aliases: string[];
  tags: string[];
  summary: string | null;
  extractions?: ActivityGcnNote[];
  circular_id?: number | null;
  origin?: string | null;
  extraction?: ActivityGcnExtractionSummary | null;
}

export interface ActivityAstroNoteMatchedObj {
  obj_id: string;
  tns_name: string | null;
}

export interface ActivityAstroNote {
  astronote_id: string;
  url: string;
  title: string;
  note_type: string | null;
  authors: string | null;
  abstract: string | null;
  keywords: string[];
  related_tns_names: string[];
  released_at: string;
  matched_objs: ActivityAstroNoteMatchedObj[];
}

export interface ActivityItem {
  kind: ActivityKind;
  created_at: string;
  obj_id: string | null;
  detail: string | null;
  groups?: ActivitySavedGroup[];
  author?: ActivityAuthor | null;
  reason?: string | null;
  gcn?: ActivityGcn | null;
  astronote?: ActivityAstroNote | null;
}

export type SourceReactionKind = "telescope" | "eyes" | "rocket" | "bogus";

export interface SourceReactionEntry {
  count: number;
  reacted_by_me: boolean;
}

export interface ActivityHighlight {
  count: number;
  highlighted_by_me: boolean;
  users?: ActivityAuthor[];
}

export interface ActivitySpectrum {
  points: [number, number][];
  instrument: string | null;
}

export interface ActivityClassification {
  name: string;
  probability: number | null;
}

export interface ActivityMlDisagreementScore {
  classification: string;
  probability: number;
}

export interface ActivityMlDisagreement {
  classes: string[];
  scores: ActivityMlDisagreementScore[];
  needs_human: boolean;
  tier: "wild_1" | "wild_2";
}

export type PredictionPresetKey =
  "extragalactic" | "nuclear" | "fast" | "variable";

export interface ActivityPrediction {
  total: number;
  my_prediction: string | null;
  closed: boolean;
  actual_classification: string | null;
  my_won: boolean | null;
  counts: Record<string, number> | null;
  default_preset: PredictionPresetKey;
}

export interface ActivityObj {
  thumbnails: ActivityThumbnail[];
  photometry: [number, number, string][];
  highlight?: ActivityHighlight;
  reactions?: Partial<Record<SourceReactionKind, SourceReactionEntry>>;
  prediction?: ActivityPrediction | null;
  recent_viewers?: number;
  redshift?: number | null;
  summary?: string | null;
  classification?: ActivityClassification | null;
  spectrum?: ActivitySpectrum | null;
  ml_disagreement?: ActivityMlDisagreement | null;
  observable_tonight?: boolean;
}

/** A user's contributions, limited to what the requester may see. */
export interface UserActivity {
  counts: Record<ActivityKind, number> | null;
  items: ActivityItem[];
  has_more: boolean;
  objs: Record<string, ActivityObj>;
  filter_colors: Record<string, string>;
}

export interface UsersResult {
  users: User[];
  totalMatches: number;
}

export const usersApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getUsers: build.query<UsersResult, Record<string, any> | void>({
      query: (filterParams) => {
        const params = buildQueryString(
          (filterParams as Record<string, string>) ?? {},
        );
        return `api/user${params ? `?${params}` : ""}`;
      },
      providesTags: ["User"],
    }),
    getUserPublicProfile: build.query<PublicProfile, number | string>({
      query: (id) => `api/user/${id}/profile`,
      providesTags: ["User", "PublicProfile"],
    }),
    getUserActivity: build.infiniteQuery<
      UserActivity,
      { id: number | string; kind: ActivityKind | null },
      number
    >({
      infiniteQueryOptions: {
        initialPageParam: 0,
        getNextPageParam: (lastPage, _pages, offset) =>
          lastPage.has_more ? offset + lastPage.items.length : undefined,
      },
      query: ({ queryArg: { id, kind }, pageParam }) =>
        `api/user/${id}/activity?offset=${pageParam}${kind ? `&kind=${kind}` : ""}`,
      providesTags: ["User", "PublicProfile"],
    }),
    patchUser: build.mutation<
      unknown,
      { id: number | string; data: Record<string, any> }
    >({
      query: ({ id, data }) => ({
        url: `api/user/${id}`,
        method: "PATCH",
        body: data,
      }),
      invalidatesTags: ["User"],
    }),
  }),
});

// Websocket-driven invalidation: refresh users on FETCH_USERS.
invalidateOnMessage("skyportal/FETCH_USERS", () => ["User"]);

export const {
  useGetUsersQuery,
  useGetUserPublicProfileQuery,
  useGetUserActivityInfiniteQuery,
  usePatchUserMutation,
} = usersApi;
