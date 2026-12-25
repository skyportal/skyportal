/**
 * Top contributors widget data (top scanners/savers and top classifiers).
 *
 * RTK Query duck replacing the legacy `topSavers` duck. Queries
 * `/api/internal/top_contributors` and invalidates on both
 * `FETCH_TOP_CONTRIBUTORS` and legacy `FETCH_TOP_SAVERS` websocket messages.
 */
import { skyportalApi } from "../api/skyportalApi";
import { invalidateOnMessage } from "../api/wsInvalidation";

export type TopContributorsMode = "savers" | "classifiers" | "predictors";

export type TopContributor = Record<string, any>;

export const topContributorsApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getTopContributors: build.query<
      TopContributor[],
      { teamID?: number | null; mode?: TopContributorsMode } | void
    >({
      query: (arg) => {
        const params = new URLSearchParams();
        if (arg?.teamID != null) params.set("teamID", String(arg.teamID));
        if (arg?.mode) params.set("mode", arg.mode);
        const qs = params.toString();
        return qs
          ? `api/internal/top_contributors?${qs}`
          : "api/internal/top_contributors";
      },
      providesTags: ["TopContributors"],
    }),
  }),
});

invalidateOnMessage("skyportal/FETCH_TOP_CONTRIBUTORS", () => [
  "TopContributors",
]);
invalidateOnMessage("skyportal/FETCH_TOP_SAVERS", () => ["TopContributors"]);

export const { useGetTopContributorsQuery } = topContributorsApi;
