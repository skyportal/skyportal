import dayjs from "dayjs";

import { buildQueryString, filterOutEmptyValues, pickParams } from "../API";
import { skyportalApi } from "../api/skyportalApi";
import { cachedQueries, invalidateOnMessage } from "../api/wsInvalidation";

export type FilterParams = Record<string, any>;

export interface PriorityMetric {
  id: number;
  created_at?: string | null;
  modified?: string | null;
  origin: string;
  name: string;
  display_name: string;
  description?: string | null;
  higher_is_better: boolean;
  author_id?: number | null;
  groups?: { id: number; name: string }[];
}

export interface SourcesResult {
  sources: { [key: string]: any }[] | null;
  totalMatches: number;
  pageNumber: number;
  numPerPage: number;
  queryID?: string | null;
  [key: string]: any;
}

const QUERY_KEYS = [
  "TNSname",
  "alias",
  "annotationsFilter",
  "annotationsFilterAfter",
  "annotationsFilterBefore",
  "annotationsFilterOrigin",
  "classifications",
  "classifications_simul",
  "classified",
  "commentsFilter",
  "commentsFilterAfter",
  "commentsFilterAuthor",
  "commentsFilterBefore",
  "createdOrModifiedAfter",
  "currentUserLabeller",
  "dec",
  "deduplicatePhotometry",
  "detectedWindowEnd",
  "detectedWindowStart",
  "endDate",
  "excludeForcedPhotometry",
  "followupRequestStatus",
  "group_ids",
  "hasBeenLabelled",
  "hasFollowupRequest",
  "hasNoSpectrum",
  "hasNoTNSname",
  "hasNotBeenLabelled",
  "hasSpectrum",
  "hasSpectrumAfter",
  "hasSpectrumBefore",
  "hasTNSname",
  "includeAnalyses",
  "includeAssociatedObjs",
  "includeCandidates",
  "includeColorMagnitude",
  "includeCommentExists",
  "includeComments",
  "includeDetectionStats",
  "includeExpiredPriorityScores",
  "includeGCNCrossmatches",
  "includeGCNNotes",
  "includeGeoJSON",
  "includeHosts",
  "includeLabellers",
  "includePeriodExists",
  "includePhotometry",
  "includePhotometryExists",
  "includeRequested",
  "includeSourcesInGcn",
  "includeSpectrumExists",
  "includeSuperObjs",
  "includeTags",
  "includeThumbnails",
  "listName",
  "localizationCumprob",
  "localizationDateobs",
  "localizationName",
  "localizationRejectSources",
  "maxLatestMagnitude",
  "maxPeakMagnitude",
  "maxRedshift",
  "minAbsGalacticLatitude",
  "minLatestMagnitude",
  "minPeakMagnitude",
  "minRedshift",
  "movingObjects",
  "nonclassifications",
  "numPerPage",
  "numberDetections",
  "origin",
  "pageNumber",
  "pendingOnly",
  "priorityMetricId",
  "priorityScoredOnly",
  "promptDeltaT",
  "queryID",
  "ra",
  "radius",
  "rejectedSourceIDs",
  "removeNested",
  "requireDetections",
  "saveSummary",
  "savedAfter",
  "savedBefore",
  "savedByCurrentUser",
  "simbadClass",
  "sortBy",
  "sortOrder",
  "sourceID",
  "spatialCatalogEntryName",
  "spatialCatalogName",
  "startDate",
  "unclassified",
  "useCache",
] as const;

const addFilterParamDefaults = (filterParams: FilterParams): FilterParams => ({
  numPerPage: 25,
  ...filterParams,
  includeColorMagnitude: true,
  includeThumbnails: true,
  includeDetectionStats: true,
  includeLabellers: true,
  includeHosts: true,
});

// The backend rejects a queryID on page 1 and requires one past it.
const withQueryCache = (params: FilterParams): FilterParams => {
  const p = { ...params };
  if (Number(p["pageNumber"] ?? 1) > 1) {
    if (p["queryID"]) p["useCache"] = true;
    else delete p["useCache"];
  } else {
    delete p["queryID"];
  }
  return p;
};

const buildSourcesUrl = (params: FilterParams, removeFalse = true): string => {
  const cleaned = filterOutEmptyValues(
    pickParams(withQueryCache(params), QUERY_KEYS),
    true,
    removeFalse,
  );
  // Backend defaults priorityScoredOnly to true; keep an explicit false.
  if (params["priorityScoredOnly"] === false) {
    cleaned["priorityScoredOnly"] = false;
  }
  return `/api/sources?${buildQueryString(cleaned)}`;
};

export const sourcesApi = skyportalApi.injectEndpoints({
  endpoints: (build) => {
    const listQuery = (extra: FilterParams = {}) =>
      build.query<SourcesResult, FilterParams | void>({
        query: (filterParams) =>
          buildSourcesUrl({
            ...addFilterParamDefaults(filterParams ?? {}),
            ...extra,
          }),
        providesTags: ["Sources"],
      });

    return {
      fetchSources: listQuery(),
      fetchSavedGroupSources: listQuery(),
      fetchPendingGroupSources: listQuery({ pendingOnly: true }),
      fetchFavoriteSources: listQuery({ listName: "favorites" }),
      fetchGcnEventSources: build.query<
        SourcesResult,
        { dateobs: any; filterParams?: FilterParams }
      >({
        query: ({ dateobs, filterParams = {} }) => {
          const params = addFilterParamDefaults(filterParams);
          params["localizationDateobs"] = dateobs;
          // startDate/endDate require the whole detection history inside the window.
          if (params["startDate"] != null) {
            params["detectedWindowStart"] ??= params["startDate"];
            delete params["startDate"];
          }
          if (params["endDate"] != null) {
            params["detectedWindowEnd"] ??= params["endDate"];
            delete params["endDate"];
          }
          if (dateobs) {
            params["detectedWindowStart"] ??= dayjs(dateobs).format(
              "YYYY-MM-DD HH:mm:ss",
            );
            params["detectedWindowEnd"] ??= dayjs(dateobs)
              .add(7, "day")
              .format("YYYY-MM-DD HH:mm:ss");
          }
          params["includeSourcesInGcn"] = true;
          params["includeGeoJSON"] = true;
          return buildSourcesUrl(params, false);
        },
        providesTags: ["Sources"],
      }),
      fetchSpatialCatalogSources: build.query<
        SourcesResult,
        { catalogName: string; entryName: string; filterParams?: FilterParams }
      >({
        query: ({ catalogName, entryName, filterParams = {} }) =>
          buildSourcesUrl({
            ...addFilterParamDefaults(filterParams),
            spatialCatalogName: catalogName,
            spatialCatalogEntryName: entryName,
          }),
        providesTags: ["Sources"],
      }),
      getAltdataInfo: build.query<{ keys: Record<string, string>[] }, void>({
        query: () => "api/internal/altdata_info",
        providesTags: ["AltdataInfo"],
      }),
      getPriorityMetrics: build.query<PriorityMetric[], void>({
        query: () => "api/priority_metrics",
        providesTags: ["PriorityMetrics"],
      }),
    };
  },
});

invalidateOnMessage("skyportal/REFRESH_PRIORITY_METRICS", () => [
  "PriorityMetrics",
]);

invalidateOnMessage("skyportal/REFRESH_FAVORITE_SOURCES", () =>
  window.location.pathname === "/favorites" ? ["Sources"] : null,
);

invalidateOnMessage("skyportal/REFRESH_SOURCE", (payload, getState) => {
  const onLoadedList = cachedQueries(getState).some(
    (entry: any) =>
      entry?.endpointName !== "fetchSources" &&
      (entry?.data?.sources as any[] | undefined)?.some(
        (s) => s.internal_key === payload?.obj_key,
      ),
  );
  return onLoadedList ? ["Sources"] : null;
});

export const {
  useFetchSourcesQuery,
  useLazyFetchSourcesQuery,
  useFetchSavedGroupSourcesQuery,
  useLazyFetchSavedGroupSourcesQuery,
  useFetchPendingGroupSourcesQuery,
  useFetchFavoriteSourcesQuery,
  useFetchGcnEventSourcesQuery,
  useLazyFetchGcnEventSourcesQuery,
  useFetchSpatialCatalogSourcesQuery,
  useGetAltdataInfoQuery,
  useGetPriorityMetricsQuery,
} = sourcesApi;
