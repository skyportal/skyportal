/**
 * News feed widget data.
 *
 * RTK Query conversion of the old `FETCH_NEWSFEED` duck. The backend returns an
 * array of news feed items; the old slice stored them under `items`, so the
 * query result is the array itself and consumers read it directly.
 *
 * The old websocket handler refetched the news feed on a FETCH_NEWSFEED
 * message; here we invalidate the "NewsFeed" tag so the active query refetches.
 */
import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";
import type {
  ActivityItem,
  ActivityKind,
  ActivityObj,
  SourceReactionKind,
} from "./users";

export type NewsFeedItem = Record<string, any>;

export interface HighlightBudget {
  remaining: number;
  limit: number;
  window_days: number;
}

export interface TopHighlightedSource {
  kind?: "source" | "astronote" | "gcn";
  obj_id?: string;
  astronote_id?: string;
  dateobs?: string;
  label?: string;
  title?: string | null;
  url?: string;
  tags?: string[];
  count: number;
  highlighted_by_me: boolean;
  classification?: string | null;
}

export interface EarlySpotterHighlight {
  obj_id: string;
  viewers: number;
  has_new_spectrum: boolean;
  new_classification?: string | null;
  first_highlighter?: boolean;
  via?: "highlight" | "telescope" | "rocket";
}

export interface PredictionPayoffItem {
  obj_id: string;
  prediction: string;
  actual_classification: string;
  won: boolean;
}

export interface UserPredictionPayoffs {
  wins: number;
  total_resolved: number;
  open: number;
  resolved: PredictionPayoffItem[];
}

export interface NewsFeedSignals {
  muted_classes?: string[];
  muted_authors?: number[];
  hidden_objs?: string[];
  followed_users?: number[];
  watched_gcns?: string[];
  muted_origins?: string[];
}

export interface BriefingBeat {
  key: string | null;
  headline: string;
  spoken: string;
}

export interface NewsFeedBriefingResponse {
  mode: "llm" | "fallback";
  title: string;
  tts_available: boolean;
  beats: BriefingBeat[];
}

export interface NewsFeedBriefingRequest {
  mode: NewsFeedMode;
  force?: boolean;
  items: Record<string, unknown>[];
}

export interface NewsFeedActivity {
  items: ActivityItem[];
  has_more: boolean;
  next_cursor: string | null;
  objs: Record<string, ActivityObj>;
  filter_colors: Record<string, string>;
  highlight_budget?: HighlightBudget;
  top_highlighted?: TopHighlightedSource[];
  early_spotter?: EarlySpotterHighlight[];
  prediction_payoffs?: UserPredictionPayoffs;
}

export type NewsFeedMode = "latest" | "for_you";

export interface NewsFeedActivityQueryArgs {
  mode?: NewsFeedMode;
  kinds?: ActivityKind[];
  teamID?: number | null;
  groupIDs?: number[];
  includeBots?: boolean;
  highlightedOnly?: boolean;
  disagreementOnly?: boolean;
  mutedOrigins?: string[];
}

export const newsFeedApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    // Optional `teamID` scopes the feed to a single team's groups; `mode` selects latest vs for_you.
    getNewsFeed: build.query<
      NewsFeedItem[],
      { teamID?: number | null; mode?: NewsFeedMode } | void
    >({
      query: (arg) => {
        const params = new URLSearchParams();
        if (arg?.teamID != null) params.set("teamID", String(arg.teamID));
        if (arg?.mode && arg.mode !== "latest") params.set("mode", arg.mode);
        const qs = params.toString();
        return qs ? `api/newsfeed?${qs}` : "api/newsfeed";
      },
      providesTags: ["NewsFeed"],
    }),
    getNewsFeedActivity: build.infiniteQuery<
      NewsFeedActivity,
      NewsFeedActivityQueryArgs,
      string | null
    >({
      infiniteQueryOptions: {
        initialPageParam: null,
        getNextPageParam: (lastPage) =>
          lastPage.has_more && lastPage.next_cursor
            ? lastPage.next_cursor
            : undefined,
      },
      query: ({ queryArg, pageParam }) => {
        const params = new URLSearchParams();
        if (pageParam) params.set("cursor", pageParam);
        if (queryArg.mode && queryArg.mode !== "latest")
          params.set("mode", queryArg.mode);
        if (queryArg.kinds?.length)
          params.set("kinds", queryArg.kinds.join(","));
        if (queryArg.teamID != null)
          params.set("teamID", String(queryArg.teamID));
        if (queryArg.groupIDs?.length)
          params.set("groupIDs", queryArg.groupIDs.join(","));
        if (queryArg.includeBots) params.set("includeBots", "true");
        if (queryArg.highlightedOnly) params.set("highlightedOnly", "true");
        if (queryArg.disagreementOnly) params.set("disagreementOnly", "true");
        if (queryArg.mutedOrigins?.length)
          params.set("mutedOrigins", queryArg.mutedOrigins.join(","));
        const qs = params.toString();
        return qs ? `api/newsfeed/activity?${qs}` : "api/newsfeed/activity";
      },
      providesTags: ["NewsFeed"],
    }),
    highlightSource: build.mutation<
      {
        obj_id: string;
        count: number;
        highlighted_by_me: boolean;
        remaining: number;
        limit: number;
      },
      string
    >({
      query: (objId) => ({
        url: `api/sources/${objId}/highlight`,
        method: "POST",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    unhighlightSource: build.mutation<
      {
        obj_id: string;
        count: number;
        highlighted_by_me: boolean;
        remaining: number;
        limit: number;
      },
      string
    >({
      query: (objId) => ({
        url: `api/sources/${objId}/highlight`,
        method: "DELETE",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    highlightAstroNote: build.mutation<
      {
        astronote_id: string;
        count: number;
        highlighted_by_me: boolean;
        remaining: number;
        limit: number;
      },
      string
    >({
      query: (astronoteId) => ({
        url: `api/astronotes/${astronoteId}/highlight`,
        method: "POST",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    unhighlightAstroNote: build.mutation<
      {
        astronote_id: string;
        count: number;
        highlighted_by_me: boolean;
        remaining: number;
        limit: number;
      },
      string
    >({
      query: (astronoteId) => ({
        url: `api/astronotes/${astronoteId}/highlight`,
        method: "DELETE",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    highlightGcnEvent: build.mutation<
      {
        dateobs: string;
        count: number;
        highlighted_by_me: boolean;
        remaining: number;
        limit: number;
      },
      string
    >({
      query: (dateobs) => ({
        url: `api/gcn_event/${encodeURIComponent(dateobs)}/highlight`,
        method: "POST",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    unhighlightGcnEvent: build.mutation<
      {
        dateobs: string;
        count: number;
        highlighted_by_me: boolean;
        remaining: number;
        limit: number;
      },
      string
    >({
      query: (dateobs) => ({
        url: `api/gcn_event/${encodeURIComponent(dateobs)}/highlight`,
        method: "DELETE",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    addSourceReaction: build.mutation<
      unknown,
      { objId: string; reaction: SourceReactionKind }
    >({
      query: ({ objId, reaction }) => ({
        url: `api/sources/${objId}/reactions`,
        method: "POST",
        body: { reaction },
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    removeSourceReaction: build.mutation<
      unknown,
      { objId: string; reaction: SourceReactionKind }
    >({
      query: ({ objId, reaction }) => ({
        url: `api/sources/${objId}/reactions?reaction=${reaction}`,
        method: "DELETE",
      }),
      invalidatesTags: ["NewsFeed"],
    }),
    placeSourcePrediction: build.mutation<
      unknown,
      { objId: string; prediction: string }
    >({
      query: ({ objId, prediction }) => ({
        url: `api/sources/${objId}/prediction`,
        method: "POST",
        body: { prediction },
      }),
      invalidatesTags: ["NewsFeed", "TopContributors"],
    }),
    withdrawSourcePrediction: build.mutation<unknown, string>({
      query: (objId) => ({
        url: `api/sources/${objId}/prediction`,
        method: "DELETE",
      }),
      invalidatesTags: ["NewsFeed", "TopContributors"],
    }),
    recordFeedImpressions: build.mutation<
      { recorded: number },
      { items: { key: string; dwell_ms: number }[] }
    >({
      query: (body) => ({
        url: "api/newsfeed/impressions",
        method: "POST",
        body,
      }),
    }),
    generateFeedBriefing: build.mutation<
      NewsFeedBriefingResponse,
      NewsFeedBriefingRequest
    >({
      query: (body) => ({
        url: "api/newsfeed/briefing",
        method: "POST",
        body,
      }),
    }),
  }),
});

// Websocket: old handler refetched the news feed on FETCH_NEWSFEED.
invalidateOnMessage("skyportal/FETCH_NEWSFEED", () => ["NewsFeed"]);

export const {
  useGetNewsFeedQuery,
  useGetNewsFeedActivityInfiniteQuery,
  useHighlightSourceMutation,
  useUnhighlightSourceMutation,
  useHighlightAstroNoteMutation,
  useUnhighlightAstroNoteMutation,
  useHighlightGcnEventMutation,
  useUnhighlightGcnEventMutation,
  useAddSourceReactionMutation,
  useRemoveSourceReactionMutation,
  usePlaceSourcePredictionMutation,
  useWithdrawSourcePredictionMutation,
  useRecordFeedImpressionsMutation,
  useGenerateFeedBriefingMutation,
} = newsFeedApi;
