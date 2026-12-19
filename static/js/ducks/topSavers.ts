/**
 * Top savers / top scanners widget data.
 *
 * RTK Query conversion of the old `FETCH_TOP_SAVERS` duck. The backend reads
 * the requesting user's widget preferences server-side, so the query takes no
 * arguments. The old slice shape was `{ savers: [...] }`; consumers now read the
 * array directly from the query result.
 *
 * The websocket `FETCH_TOP_SAVERS` message refetched the list; here it is
 * bridged to cache invalidation of the `TopSaver` tag via `invalidateOnMessage`.
 */
import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";

export type TopSaversMode = "savers" | "classifiers";

export type TopSaver = Record<string, any>;

export const topSaversApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getTopSavers: build.query<
      TopSaver[],
      { teamID?: number | null; mode?: TopSaversMode } | void
    >({
      query: (arg) => {
        const params = new URLSearchParams();
        if (arg?.teamID != null) params.set("teamID", String(arg.teamID));
        if (arg?.mode) params.set("mode", arg.mode);
        const qs = params.toString();
        return qs
          ? `api/internal/source_savers?${qs}`
          : "api/internal/source_savers";
      },
      providesTags: ["TopSaver"],
    }),
  }),
});

// Websocket: old handler refetched top savers on FETCH_TOP_SAVERS.
invalidateOnMessage("skyportal/FETCH_TOP_SAVERS", () => ["TopSaver"]);

export const { useGetTopSaversQuery } = topSaversApi;
