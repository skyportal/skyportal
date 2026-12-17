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
import type { ActivityItem, ActivityKind, ActivityObj } from "./users";

export type NewsFeedItem = Record<string, any>;

export interface NewsFeedActivity {
  items: ActivityItem[];
  has_more: boolean;
  next_cursor: string | null;
  objs: Record<string, ActivityObj>;
  filter_colors: Record<string, string>;
}

export type NewsFeedMode = "latest" | "for_you";

export interface NewsFeedActivityQueryArgs {
  mode?: NewsFeedMode;
  kind?: ActivityKind | null;
  teamID?: number | null;
  groupIDs?: number[];
  includeBots?: boolean;
}

export const newsFeedApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    // Optional `teamID` scopes the feed to a single team's groups.
    getNewsFeed: build.query<NewsFeedItem[], { teamID?: number | null } | void>(
      {
        query: (arg) =>
          arg && arg.teamID != null
            ? `api/newsfeed?teamID=${arg.teamID}`
            : "api/newsfeed",
        providesTags: ["NewsFeed"],
      },
    ),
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
        if (queryArg.kind) params.set("kind", queryArg.kind);
        if (queryArg.teamID != null)
          params.set("teamID", String(queryArg.teamID));
        if (queryArg.groupIDs?.length)
          params.set("groupIDs", queryArg.groupIDs.join(","));
        if (queryArg.includeBots) params.set("includeBots", "true");
        const qs = params.toString();
        return qs ? `api/newsfeed/activity?${qs}` : "api/newsfeed/activity";
      },
      providesTags: ["NewsFeed"],
    }),
  }),
});

// Websocket: old handler refetched the news feed on FETCH_NEWSFEED.
invalidateOnMessage("skyportal/FETCH_NEWSFEED", () => ["NewsFeed"]);

export const { useGetNewsFeedQuery, useGetNewsFeedActivityInfiniteQuery } =
  newsFeedApi;
