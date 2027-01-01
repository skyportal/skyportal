import { useCallback, useState } from "react";
import { useSearchParams } from "react-router-dom";

import Alert from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";

import { showNotification } from "baselayer/components/Notifications";
import SourceTable from "./SourceTable";
import { DownloadProgressDialog } from "../ProgressIndicators";
import { useAppDispatch } from "../../types/hooks";
import {
  useFetchSourcesQuery,
  useLazyFetchSourcesQuery,
} from "../../ducks/sources";
import { useGetDbInfoQuery } from "../../ducks/dbInfo";

const EMPTY_SOURCES: any[] = [];

const DEFAULT_NUM_PER_PAGE = 25;

const ARRAY_FILTER_KEYS = ["classifications", "nonclassifications"] as const;

const BOOLEAN_FILTER_KEYS = [
  "classifications_simul",
  "unclassified",
  "hasTNSname",
  "hasSpectrum",
  "hasFollowupRequest",
  "hasBeenLabelled",
  "hasNotBeenLabelled",
  "currentUserLabeller",
  "requireDetections",
] as const;

const STRING_FILTER_KEYS = [
  "sourceID",
  "commentsFilter",
  "ra",
  "dec",
  "radius",
  "savedAfter",
  "savedBefore",
  "startDate",
  "endDate",
  "simbadClass",
  "minRedshift",
  "maxRedshift",
  "minPeakMagnitude",
  "maxPeakMagnitude",
  "minLatestMagnitude",
  "maxLatestMagnitude",
  "alias",
  "origin",
  "annotationsFilter",
  "commentsFilterAuthor",
  "annotationsFilterOrigin",
  "commentsFilterAfter",
  "commentsFilterBefore",
  "annotationsFilterAfter",
  "annotationsFilterBefore",
  "hasSpectrumAfter",
  "hasSpectrumBefore",
  "followupRequestStatus",
  "localizationDateobs",
  "localizationName",
  "spatialCatalogName",
  "spatialCatalogEntryName",
] as const;

const MANAGED_URL_KEYS: readonly string[] = [
  "pageNumber",
  "numPerPage",
  "sortBy",
  "sortOrder",
  "priorityMetricId",
  "priorityScoredOnly",
  ...ARRAY_FILTER_KEYS,
  ...BOOLEAN_FILTER_KEYS,
  ...STRING_FILTER_KEYS,
];

const parsePositiveInt = (raw: string | null): number | null => {
  if (!raw) return null;
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
};

const parseSourceSearchParams = (searchParams: URLSearchParams) => {
  const filterData: Record<string, any> = {};

  for (const key of ARRAY_FILTER_KEYS) {
    const values = searchParams.getAll(key).filter(Boolean);
    if (values.length > 0) {
      filterData[key] = values;
    }
  }

  for (const key of BOOLEAN_FILTER_KEYS) {
    const raw = searchParams.get(key);
    if (raw === "true") {
      filterData[key] = true;
    } else if (raw === "false" && key === "requireDetections") {
      filterData[key] = false;
    }
  }

  for (const key of STRING_FILTER_KEYS) {
    const raw = searchParams.get(key);
    if (raw !== null && raw !== "") {
      filterData[key] = raw;
    }
  }

  const priorityMetricId = parsePositiveInt(
    searchParams.get("priorityMetricId"),
  );
  const priorityScoredOnly =
    searchParams.get("priorityScoredOnly") === "false" ? false : true;
  if (priorityMetricId != null) {
    filterData["priorityMetricId"] = priorityMetricId;
    filterData["priorityScoredOnly"] = priorityScoredOnly;
  }

  const queryParams: Record<string, any> = { ...filterData };

  const pageNumber = parsePositiveInt(searchParams.get("pageNumber"));
  if (pageNumber != null && pageNumber > 1) {
    queryParams["pageNumber"] = pageNumber;
  }

  const numPerPage = parsePositiveInt(searchParams.get("numPerPage"));
  if (numPerPage != null && numPerPage !== DEFAULT_NUM_PER_PAGE) {
    queryParams["numPerPage"] = numPerPage;
  }

  const sortBy = searchParams.get("sortBy");
  const sortOrder = searchParams.get("sortOrder");
  let initialSortData: { name: string; direction: "asc" | "desc" } | null =
    null;
  if (sortBy && (sortOrder === "asc" || sortOrder === "desc")) {
    queryParams["sortBy"] = sortBy;
    queryParams["sortOrder"] = sortOrder;
    initialSortData = { name: sortBy, direction: sortOrder };
  }

  return {
    queryParams,
    initialFilterData: filterData,
    initialSortData,
    initialPriorityMetricId: priorityMetricId,
    initialPriorityScoredOnly: priorityScoredOnly,
  };
};

const stableStringify = (obj: Record<string, any>): string =>
  JSON.stringify(
    Object.keys(obj)
      .sort()
      .reduce((acc: Record<string, any>, k) => {
        if (obj[k] !== undefined) {
          acc[k] = obj[k];
        }
        return acc;
      }, {}),
  );

const SavedSources = () => {
  const dispatch = useAppDispatch();
  const [searchParams, setSearchParams] = useSearchParams();
  const [initialState] = useState(() => parseSourceSearchParams(searchParams));

  const [queryParams, setQueryParams] = useState<Record<string, any>>(
    () => initialState.queryParams,
  );
  const {
    data: sourcesState,
    isFetching,
    refetch,
  } = useFetchSourcesQuery(queryParams);
  const [fetchSourcesTrigger] = useLazyFetchSourcesQuery();
  const sourceTableEmpty = !!useGetDbInfoQuery().data?.["source_table_empty"];

  const syncSearchParams = useCallback(
    (data: Record<string, any>) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const key of MANAGED_URL_KEYS) {
            next.delete(key);
          }

          if (data["pageNumber"] != null && Number(data["pageNumber"]) > 1) {
            next.set("pageNumber", String(data["pageNumber"]));
          }
          if (
            data["numPerPage"] != null &&
            Number(data["numPerPage"]) !== DEFAULT_NUM_PER_PAGE
          ) {
            next.set("numPerPage", String(data["numPerPage"]));
          }
          if (data["sortBy"] && data["sortOrder"]) {
            next.set("sortBy", String(data["sortBy"]));
            next.set("sortOrder", String(data["sortOrder"]));
          }
          if (data["priorityMetricId"] != null) {
            next.set("priorityMetricId", String(data["priorityMetricId"]));
            if (data["priorityScoredOnly"] === false) {
              next.set("priorityScoredOnly", "false");
            }
          }

          for (const key of ARRAY_FILTER_KEYS) {
            const value = data[key];
            if (Array.isArray(value)) {
              value.forEach((v) => {
                if (v !== undefined && v !== null && v !== "") {
                  next.append(key, String(v));
                }
              });
            } else if (typeof value === "string" && value !== "") {
              next.append(key, value);
            }
          }

          for (const key of BOOLEAN_FILTER_KEYS) {
            const value = data[key];
            if (value === true) {
              next.set(key, "true");
            } else if (value === false && key === "requireDetections") {
              next.set(key, "false");
            }
          }

          for (const key of STRING_FILTER_KEYS) {
            const value = data[key];
            if (value !== undefined && value !== null && value !== "") {
              next.set(key, String(value));
            }
          }

          return next;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  const [downloadProgressCurrent, setDownloadProgressCurrent] = useState(0);
  const [downloadProgressTotal, setDownloadProgressTotal] = useState(0);

  const handleSourceTablePagination = (
    pageNumber: number,
    numPerPage: number,
    sortData: any,
    filterData: any,
  ) => {
    const data: Record<string, any> = {
      ...filterData,
      pageNumber,
      numPerPage,
    };
    if (sortData?.name) {
      data["sortBy"] = sortData.name;
      data["sortOrder"] = sortData.direction;
    }
    const isSameQuery = stableStringify(data) === stableStringify(queryParams);
    setQueryParams(data);
    syncSearchParams(data);
    if (isSameQuery) {
      refetch();
    }
  };

  const handleSourceTableSorting = (sortData: any, filterData: any) =>
    handleSourceTablePagination(
      1,
      queryParams["numPerPage"] ??
        sourcesState?.numPerPage ??
        DEFAULT_NUM_PER_PAGE,
      sortData,
      filterData,
    );

  const handleSourcesDownload = async () => {
    if (!sourcesState?.totalMatches) {
      dispatch(showNotification("No sources to download", "warning"));
      return [];
    }
    const { totalMatches, numPerPage } = sourcesState;
    const sourceAll: any[] = [];
    let downloadQueryID: string | null = null;

    setDownloadProgressTotal(totalMatches);
    for (let i = 1; i <= Math.ceil(totalMatches / numPerPage); i += 1) {
      try {
        // eslint-disable-next-line no-await-in-loop
        const result: any = await fetchSourcesTrigger({
          ...queryParams,
          pageNumber: i,
          numPerPage,
          useCache: true,
          queryID: i > 1 ? downloadQueryID : null,
        }).unwrap();
        downloadQueryID = result?.queryID ?? downloadQueryID;
        sourceAll.push(...result.sources);
        setDownloadProgressCurrent(sourceAll.length);
      } catch {
        dispatch(
          showNotification(
            sourceAll.length
              ? "Failed to fetch some sources, please try again. Sources fetched so far will be downloaded."
              : "Failed to fetch some sources. Download cancelled.",
            "error",
          ),
        );
        break;
      }
    }
    setDownloadProgressCurrent(0);
    setDownloadProgressTotal(0);
    if (sourceAll.length === totalMatches) {
      dispatch(showNotification("Sources downloaded successfully"));
    }
    return sourceAll;
  };

  return (
    <>
      {sourceTableEmpty && (
        <Alert severity="warning">
          <AlertTitle>The Sources table is currently empty</AlertTitle>
          For help with initializing the database, see the{" "}
          <a href="https://docs.skyportal.io/setup.html">
            getting started documentation
          </a>
          . Or click the <b>+</b> icon in the upper right corner of the table to
          add a source.
        </Alert>
      )}
      <SourceTable
        sources={sourcesState?.sources || EMPTY_SOURCES}
        paginateCallback={handleSourceTablePagination}
        totalMatches={sourcesState?.totalMatches || 0}
        pageNumber={sourcesState?.pageNumber || queryParams["pageNumber"] || 1}
        numPerPage={
          sourcesState?.numPerPage ||
          queryParams["numPerPage"] ||
          DEFAULT_NUM_PER_PAGE
        }
        sortingCallback={handleSourceTableSorting}
        downloadCallback={handleSourcesDownload}
        initialPriorityMetricId={initialState.initialPriorityMetricId}
        initialPriorityScoredOnly={initialState.initialPriorityScoredOnly}
        initialFilterData={initialState.initialFilterData}
        initialSortData={initialState.initialSortData}
        fixedHeader
        isLoading={isFetching}
      />
      <DownloadProgressDialog
        current={downloadProgressCurrent}
        total={downloadProgressTotal}
        label="sources"
      />
    </>
  );
};

export default SavedSources;
