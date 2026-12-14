import { Activity, lazy, Suspense, useCallback, useState } from "react";
import { useSearchParams } from "react-router-dom";

import Alert from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Spinner from "../Spinner";
import { useIsAnonymous } from "../../ducks/profile";
import { useActiveTeam } from "../../ducks/teams";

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

const parsePriorityMetricId = (raw: string | null): number | null => {
  if (!raw) return null;
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
};

const SavedSources = () => {
  const dispatch = useAppDispatch();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPriorityMetricId = parsePriorityMetricId(
    searchParams.get("priorityMetricId"),
  );

  const [queryParams, setQueryParams] = useState<any>(() =>
    initialPriorityMetricId != null
      ? { priorityMetricId: initialPriorityMetricId, priorityScoredOnly: true }
      : {},
  );
  const { data: sourcesState, isFetching } = useFetchSourcesQuery(queryParams);
  const [fetchSourcesTrigger] = useLazyFetchSourcesQuery();
  const sourceTableEmpty = !!useGetDbInfoQuery().data?.["source_table_empty"];

  const handlePriorityMetricChange = useCallback(
    (metricId: number | null) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (metricId != null) {
            next.set("priorityMetricId", String(metricId));
          } else {
            next.delete("priorityMetricId");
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
    const data: any = {
      ...filterData,
      pageNumber,
      numPerPage,
    };
    if (sortData?.name) {
      data.sortBy = sortData.name;
      data.sortOrder = sortData.direction;
    }
    setQueryParams(data);
    fetchSourcesTrigger(data);
  };

  const handleSourceTableSorting = (sortData: any, filterData: any) =>
    handleSourceTablePagination(
      1,
      queryParams.numPerPage,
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
        pageNumber={sourcesState?.pageNumber || 1}
        numPerPage={sourcesState?.numPerPage || 25}
        sortingCallback={handleSourceTableSorting}
        downloadCallback={handleSourcesDownload}
        initialPriorityMetricId={initialPriorityMetricId}
        onPriorityMetricChange={handlePriorityMetricChange}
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

const SourceAnnotationPanel = lazy(
  () => import("./explorer/SourceAnnotationPanel"),
);

const SourceList = () => {
  const isAnonymous = useIsAnonymous();
  const teamFeatures = useActiveTeam().activeTeam?.features ?? [];
  const [searchParams, setSearchParams] = useSearchParams();
  const explorer = !isAnonymous && teamFeatures.includes("annotation_explorer");
  const annotations = explorer && searchParams.get("view") === "annotations";

  return (
    <>
      {explorer && (
        <Tabs
          aria-label="Sources views"
          value={annotations ? "annotations" : "sources"}
          onChange={(_, view) => {
            const next = new URLSearchParams(searchParams);
            if (view === "annotations") next.set("view", view);
            else next.delete("view");
            setSearchParams(next);
          }}
        >
          <Tab value="sources" label="Saved sources" />
          <Tab value="annotations" label="Annotation columns" />
        </Tabs>
      )}
      <Activity mode={annotations ? "hidden" : "visible"}>
        <SavedSources />
      </Activity>
      {annotations && (
        <Suspense fallback={<Spinner />}>
          <SourceAnnotationPanel mode="table" />
        </Suspense>
      )}
    </>
  );
};

export default SourceList;
