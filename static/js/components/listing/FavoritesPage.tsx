import { useState } from "react";

import { makeStyles } from "tss-react/mui";
import Typography from "@mui/material/Typography";
import CircularProgress from "@mui/material/CircularProgress";
import SourceTable from "../source/SourceTable";

import { useFetchFavoriteSourcesQuery } from "../../ducks/sources";

const useStyles = makeStyles()((theme) => ({
  chip: {
    margin: theme.spacing(0.5),
  },
  source: {},
  commentListContainer: {
    height: "15rem",
    overflowY: "scroll",
    padding: "0.5rem 0",
  },
  tableGrid: {
    width: "100%",
  },
}));

const NON_FILTER_QUERY_KEYS = new Set([
  "pageNumber",
  "numPerPage",
  "sortBy",
  "sortOrder",
]);

const hasActiveFilterParams = (params: Record<string, any>) =>
  Object.entries(params).some(
    ([key, value]) =>
      !NON_FILTER_QUERY_KEYS.has(key) &&
      value !== undefined &&
      value !== null &&
      value !== "" &&
      !(Array.isArray(value) && value.length === 0),
  );

const FavoritesPage = () => {
  const { classes } = useStyles();
  const [sourcesRowsPerPage, setSourcesRowsPerPage] = useState<number | null>(
    null,
  );
  const [queryParams, setQueryParams] = useState<any>({});

  const { data: sourcesState, isFetching } =
    useFetchFavoriteSourcesQuery(queryParams);
  const effectiveRowsPerPage =
    sourcesRowsPerPage ?? sourcesState?.numPerPage ?? 25;

  const handleSourcesTableSorting = (sortData: any, filterData: any) => {
    setQueryParams({
      ...filterData,
      pageNumber: 1,
      numPerPage: effectiveRowsPerPage,
      sortBy: sortData.name,
      sortOrder: sortData.direction,
    });
  };

  const handleSourcesTablePagination = (
    pageNumber: number,
    numPerPage: number,
    sortData: any,
    filterData: any,
  ) => {
    setSourcesRowsPerPage(numPerPage);
    const data: any = {
      ...filterData,
      pageNumber,
      numPerPage,
    };
    if (sortData && Object.keys(sortData).length > 0) {
      data.sortBy = sortData.name;
      data.sortOrder = sortData.direction;
    }
    setQueryParams(data);
  };

  if (sourcesState == null) {
    return <CircularProgress />;
  }

  const hasFilters = hasActiveFilterParams(queryParams);

  if (
    !hasFilters &&
    (!sourcesState.sources || sourcesState.sources.length === 0)
  ) {
    return (
      <div className={classes.source}>
        <Typography variant="h4" gutterBottom align="center">
          Favorite sources
        </Typography>
        <br />
        <Typography variant="h5" align="center">
          No sources have been saved as favorites.
        </Typography>
      </div>
    );
  }

  return (
    <div className={classes.source}>
      {!!sourcesState.sources && (
        <SourceTable
          sources={sourcesState.sources}
          title="Favorite sources"
          paginateCallback={handleSourcesTablePagination}
          pageNumber={sourcesState.pageNumber}
          totalMatches={sourcesState.totalMatches}
          numPerPage={sourcesState.numPerPage}
          sortingCallback={handleSourcesTableSorting}
          isLoading={isFetching}
        />
      )}
    </div>
  );
};

export default FavoritesPage;
