import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetGroupQuery } from "../../ducks/group";
import { useState } from "react";
import { useAppDispatch } from "../../types/hooks";

import { showNotification } from "baselayer/components/Notifications";

import SourceTable from "../source/SourceTable";
import withRouter from "../withRouter";
import { DownloadProgressDialog } from "../ProgressIndicators";
import Spinner from "../Spinner";
import SegmentedControl from "../SegmentedControl";

import {
  useFetchSavedGroupSourcesQuery,
  useFetchPendingGroupSourcesQuery,
  useLazyFetchSavedGroupSourcesQuery,
} from "../../ducks/sources";
import { Box } from "@mui/material";

interface GroupSourcesProps {
  route: {
    id: string;
  };
}

const GroupSources = ({ route }: GroupSourcesProps) => {
  const dispatch = useAppDispatch();
  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const { data: group } = useGetGroupQuery(route.id);
  const [movingObjects, setMovingObjects] = useState(
    () =>
      !!group?.filters?.length &&
      group.filters.every(
        (f: any) => f.altdata?.sso || f.altdata?.movingObjects,
      ),
  );
  const [savedSourcesRowsPerPage, setSavedSourcesRowsPerPage] = useState(25);
  const [pendingSourcesRowsPerPage, setPendingSourcesRowsPerPage] =
    useState(25);
  const [sorting, setSorting] = useState<any>(null);
  const [filtering, setFiltering] = useState<any>(null);
  const [downloadProgressCurrent, setDownloadProgressCurrent] = useState(0);
  const [downloadProgressTotal, setDownloadProgressTotal] = useState(0);

  const [savedQueryParams, setSavedQueryParams] = useState<any>({
    group_ids: [route.id],
    pageNumber: 1,
    numPerPage: 25,
  });
  const [pendingQueryParams, setPendingQueryParams] = useState<any>({
    group_ids: [route.id],
    pageNumber: 1,
    numPerPage: 25,
  });

  const { data: savedSourcesState } = useFetchSavedGroupSourcesQuery({
    ...savedQueryParams,
    movingObjects,
  });
  const { data: pendingSourcesState } = useFetchPendingGroupSourcesQuery({
    ...pendingQueryParams,
    movingObjects,
  });
  const [fetchSavedGroupSourcesTrigger] = useLazyFetchSavedGroupSourcesQuery();

  if (
    !savedSourcesState?.sources ||
    !pendingSourcesState?.sources ||
    savedSourcesState["group_id"] !== parseInt(route.id, 10) ||
    pendingSourcesState["group_id"] !== parseInt(route.id, 10)
  )
    return <Spinner />;

  const groupID = parseInt(route.id, 10);

  const groupName = groups?.filter((g: any) => g.id === groupID)[0]?.name || "";

  const changeView = (moving: boolean) => {
    setMovingObjects(moving);
    setSavedQueryParams({
      group_ids: [route.id],
      pageNumber: 1,
      numPerPage: savedSourcesRowsPerPage,
    });
    setPendingQueryParams({
      group_ids: [route.id],
      pageNumber: 1,
      numPerPage: pendingSourcesRowsPerPage,
    });
    setSorting(null);
    setFiltering(null);
  };

  const handleSavedSourcesTableSorting = (sortData: any, filterData: any) => {
    setSavedQueryParams({
      ...filterData,
      group_ids: [route.id],
      pageNumber: 1,
      numPerPage: savedSourcesRowsPerPage,
      sortBy: sortData.name,
      sortOrder: sortData.direction,
    });
  };

  const handleSavedSourcesTablePagination = (
    pageNumber: number,
    numPerPage: number,
    sortData: any,
    filterData: any,
  ) => {
    setSavedSourcesRowsPerPage(numPerPage);
    const data: any = {
      ...filterData,
      group_ids: [route.id],
      pageNumber,
      numPerPage,
    };
    if (sortData && Object.keys(sortData).length > 0) {
      data.sortBy = sortData.name;
      data.sortOrder = sortData.direction;
    }
    setSavedQueryParams(data);
    setSorting(sortData);
    setFiltering(filterData);
  };

  const handlePendingSourcesTableSorting = (sortData: any, filterData: any) => {
    setPendingQueryParams({
      ...filterData,
      group_ids: [route.id],
      pageNumber: 1,
      numPerPage: pendingSourcesRowsPerPage,
      sortBy: sortData.name,
      sortOrder: sortData.direction,
    });
    setSorting(sortData);
    setFiltering(filterData);
  };

  const handlePendingSourcesTablePagination = (
    pageNumber: number,
    numPerPage: number,
    sortData: any,
    filterData: any,
  ) => {
    setPendingSourcesRowsPerPage(numPerPage);
    const data: any = {
      ...filterData,
      group_ids: [route.id],
      pageNumber,
      numPerPage,
    };
    if (sortData && Object.keys(sortData).length > 0) {
      data.sortBy = sortData.name;
      data.sortOrder = sortData.direction;
    }
    setPendingQueryParams(data);
  };

  const handleSourcesDownload = async () => {
    const sourceAll: any[] = [];
    if (savedSourcesState.totalMatches === 0) {
      await dispatch(showNotification("No sources to download", "warning"));
    } else {
      setDownloadProgressTotal(savedSourcesState.totalMatches);
      for (
        let i = 1;
        i <=
        Math.ceil(
          savedSourcesState.totalMatches / savedSourcesState.numPerPage,
        );
        i += 1
      ) {
        const data: any = {
          ...filtering,
          group_ids: [route.id],
          pageNumber: i,
          numPerPage: savedSourcesState.numPerPage,
          movingObjects,
        };
        if (sorting) {
          data.sortBy = sorting.name;
          data.sortOrder = sorting.direction;
        }
        /* eslint-disable no-await-in-loop */
        try {
          const result: any =
            await fetchSavedGroupSourcesTrigger(data).unwrap();
          sourceAll.push(...result.sources);
          setDownloadProgressCurrent(sourceAll.length);
          setDownloadProgressTotal(savedSourcesState.totalMatches);
        } catch {
          setDownloadProgressCurrent(0);
          setDownloadProgressTotal(0);
          if (sourceAll?.length === 0) {
            dispatch(
              showNotification(
                "Failed to fetch some sources. Download cancelled.",
                "error",
              ),
            );
          } else {
            dispatch(
              showNotification(
                "Failed to fetch some sources, please try again. Sources fetched so far will be downloaded.",
                "error",
              ),
            );
          }
          break;
        }
      }
    }
    setDownloadProgressCurrent(0);
    setDownloadProgressTotal(0);
    if (sourceAll?.length === savedSourcesState.totalMatches) {
      dispatch(showNotification("Sources downloaded successfully"));
    }
    return sourceAll;
  };

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: "1rem", p: 1.5 }}>
      {!!savedSourcesState.sources && (
        <SourceTable
          key={`saved-${movingObjects}`}
          sources={savedSourcesState.sources}
          title={`${groupName} sources`}
          movingObjects={movingObjects}
          toolbarLeading={
            <SegmentedControl
              size="small"
              value={movingObjects}
              onChange={changeView}
              options={[
                { value: false, label: "All sources" },
                { value: true, label: "Moving objects" },
              ]}
            />
          }
          sourceStatus="saved"
          groupID={groupID}
          paginateCallback={handleSavedSourcesTablePagination}
          pageNumber={savedSourcesState.pageNumber}
          totalMatches={savedSourcesState.totalMatches}
          numPerPage={savedSourcesState.numPerPage}
          sortingCallback={handleSavedSourcesTableSorting}
          downloadCallback={handleSourcesDownload}
        />
      )}
      {!!pendingSourcesState.sources && (
        <SourceTable
          key={`requested-${movingObjects}`}
          sources={pendingSourcesState.sources}
          title="Requested to save"
          movingObjects={movingObjects}
          sourceStatus="requested"
          groupID={groupID}
          paginateCallback={handlePendingSourcesTablePagination}
          pageNumber={pendingSourcesState.pageNumber}
          totalMatches={pendingSourcesState.totalMatches}
          numPerPage={pendingSourcesState.numPerPage}
          sortingCallback={handlePendingSourcesTableSorting}
          downloadCallback={handleSourcesDownload}
        />
      )}
      <DownloadProgressDialog
        current={downloadProgressCurrent}
        total={downloadProgressTotal}
        label="sources"
      />
    </Box>
  );
};

export default withRouter(GroupSources);
