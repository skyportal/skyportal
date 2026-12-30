import {
  useGetProfileQuery,
  useIsReadOnly,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import React, {
  Suspense,
  useEffect,
  useState,
  useMemo,
  useCallback,
  useRef,
} from "react";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";

import IconButton from "@mui/material/IconButton";
import FormControlLabel from "@mui/material/FormControlLabel";
import AddIcon from "@mui/icons-material/Add";
import Chip from "@mui/material/Chip";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutlined";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import PictureAsPdfIcon from "@mui/icons-material/PictureAsPdf";
import FilterListIcon from "@mui/icons-material/FilterList";
import DownloadIcon from "@mui/icons-material/Download";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import KeyboardArrowRightIcon from "@mui/icons-material/KeyboardArrowRight";
import Select from "@mui/material/Select";
import MenuItem from "@mui/material/MenuItem";
import MuiLink from "@mui/material/Link";
import Divider from "@mui/material/Divider";
import TextField from "@mui/material/TextField";
import Box from "@mui/material/Box";
import InputAdornment from "@mui/material/InputAdornment";
import Popover from "@mui/material/Popover";
import Checkbox from "@mui/material/Checkbox";
import CheckIcon from "@mui/icons-material/Check";
import ClearIcon from "@mui/icons-material/Clear";
import InfoIcon from "@mui/icons-material/Info";
import QuestionMarkIcon from "@mui/icons-material/QuestionMark";
import PriorityHigh from "@mui/icons-material/PriorityHigh";
import PlaylistAddIcon from "@mui/icons-material/PlaylistAdd";
import SearchIcon from "@mui/icons-material/Search";
import CircularProgress from "@mui/material/CircularProgress";
import Tooltip from "@mui/material/Tooltip";
import SearchableSelect from "../SearchableSelect";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import StyledDataGrid, {
  DataGridToolbar,
  FULL_PAGE_HEIGHT,
} from "../StyledDataGrid";
import ExpandableCell, { ExpandableColumnHeader } from "../ExpandableCell";
import DisplayPhotStats from "./DisplayPhotStats";

import { dec_to_dms, mjd_to_utc, ra_to_hours } from "../../units";
import ShowClassification, {
  ClassificationCard,
  VoteButton,
  cardTooltipSlotProps,
} from "../classification/ShowClassification";
import FavoritesButton from "../listing/FavoritesButton";
import {
  useDeleteClassificationsMutation,
  useAddClassificationVoteMutation,
  useAddSourceLabelsMutation,
  useDeleteSourceLabelsMutation,
  useAcceptSaveRequestMutation,
  useDeclineSaveRequestMutation,
} from "../../ducks/source";
import {
  type PriorityMetric,
  useGetAltdataInfoQuery,
  useGetPriorityMetricsQuery,
} from "../../ducks/sources";
import {
  formatPriorityPillLabel,
  formatPriorityScore,
  getPriorityTrend,
  isPriorityTrendImproved,
  type SourcePriorityScore,
} from "./priorityScoreUtils";
import { useGetSourcesInGcnQuery } from "../../ducks/sourcesingcn";
import { useGetGcnEventQuery } from "../../ducks/gcnEvent";
import { useGetTagOptionsQuery } from "../../ducks/objectTags";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import { useGetAnnotationsInfoQuery } from "../../ducks/candidate/candidates";
import { getContrastColor } from "../ObjectTags";
import { filterOutEmptyValues } from "../../API";
import { download } from "../../utils/download";
import useDebounced from "../../hooks/useDebounced";
import { getAnnotationValueString } from "../candidate/ScanningPageCandidateAnnotations";
import {
  altdataKeyForField,
  buildAltdataColumnMeta,
  buildAnnotationColumnMeta,
  buildColumnPickerOptions,
  filterColumnPickerOptions,
  originKeyForAnnotationField,
} from "./sourceTableColumns";
import ConfirmSourceInGCN from "./ConfirmSourceInGCN";
import AnomalyReviewCell, { ANOMALY_METRIC_ORIGIN } from "./AnomalyReviewCell";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import { sbdbUrl } from "../moving_object/KnownObjectChip";

const SourceDetailPanel = React.lazy(() => import("./SourceDetailPanel"));
const SourceTableFilterForm = React.lazy(
  () => import("./SourceTableFilterForm"),
);
const NewSource = React.lazy(() => import("./NewSource"));

// Inline `= []` defaults would invalidate the `columns` memo every render.
const EMPTY_ARRAY: any[] = [];
const EMPTY_OBJECT: Record<string, any> = {};

const SERVER_SORT_FIELD: Record<string, string> = {
  id: "id",
  alias: "alias",
  origin: "origin",
  ra: "ra",
  dec: "dec",
  ra_sex: "ra",
  dec_sex: "dec",
  l: "l",
  b: "b",
  redshift: "redshift",
  host: "host",
  host_offset: "host_offset",
  saved_at: "saved_at",
  gcn_status: "gcn_status",
  priority: "priority",
};

const NON_CHIP_FILTER_KEYS = new Set([
  "priorityMetricId",
  "priorityScoredOnly",
  "ra",
  "dec",
  "radius",
]);

interface FilterChipItem {
  key: string;
  label: string;
}

const buildFilterChips = (
  filterData: Record<string, any> | null | undefined,
  activeToolbarKey?: string,
  activeToolbarValue?: string,
): FilterChipItem[] => {
  if (!filterData) return [];
  const chips: FilterChipItem[] = [];
  const hasPosition =
    filterData["ra"] !== undefined ||
    filterData["dec"] !== undefined ||
    filterData["radius"] !== undefined;
  if (hasPosition) {
    chips.push({
      key: "position",
      label: `position: ${filterData["ra"] ?? ""} (RA), ${filterData["dec"] ?? ""} (Dec), ${filterData["radius"] ?? ""} (Radius)`,
    });
  }
  Object.entries(filterData).forEach(([key, value]) => {
    if (NON_CHIP_FILTER_KEYS.has(key)) return;
    if (value === undefined || value === null || value === "") return;
    if (Array.isArray(value) && value.length === 0) return;
    if (
      activeToolbarKey &&
      key === activeToolbarKey &&
      activeToolbarValue &&
      String(value) === activeToolbarValue
    ) {
      return;
    }
    const formatted = Array.isArray(value) ? value.join(", ") : String(value);
    chips.push({
      key,
      label: `${key}: ${formatted}`,
    });
  });
  return chips;
};

const RenderShowClassification = React.memo(({ source }: { source: any }) => {
  const dispatch = useAppDispatch();
  const [deleteClassificationsMutation] = useDeleteClassificationsMutation();
  const [addClassificationVote] = useAddClassificationVoteMutation();
  const { data: currentUser } = useGetProfileQuery();
  const { data: taxonomyList = [] } = useGetTaxonomiesQuery();
  const [dialogOpen, setDialogOpen] = useState(false);

  const deleteClassifications = async () => {
    try {
      await deleteClassificationsMutation(source.id).unwrap();
      dispatch(showNotification("Classification deleted"));
      setDialogOpen(false);
    } catch {
      // error notification handled by the baseQuery
    }
  };

  const addVotes = (vote: number) => {
    source.classifications?.forEach((c: any) =>
      addClassificationVote({ classification_id: c.id, data: { vote } }),
    );
    dispatch(showNotification("Votes registered"));
  };

  const votedAll = (vote: number) =>
    source.classifications?.every((c: any) =>
      c.votes?.some(
        (v: any) => v.voter_id === currentUser?.id && v.vote === vote,
      ),
    );
  const upvoted = votedAll(1);
  const downvoted = !upvoted && votedAll(-1);

  const permission =
    currentUser?.permissions.includes("System admin") ||
    currentUser?.permissions.includes("Manage groups") ||
    JSON.parse(window.localStorage.getItem("CURRENT_GROUP_ADMIN") as any);

  return (
    <>
      <Tooltip
        placement="top-start"
        disableFocusListener
        disableTouchListener
        slotProps={cardTooltipSlotProps}
        title={
          <ClassificationCard
            title="All classifications"
            action={
              permission && (
                <IconButton
                  id="delete_classifications"
                  size="small"
                  aria-label="Delete all classifications"
                  onClick={() => setDialogOpen(true)}
                  sx={{ color: "text.secondary" }}
                >
                  <DeleteOutlineIcon fontSize="small" />
                </IconButton>
              )
            }
            footer={
              <>
                <VoteButton
                  id="up_vote"
                  up
                  active={upvoted}
                  onClick={() => addVotes(upvoted ? 0 : 1)}
                />
                <VoteButton
                  id="down_vote"
                  active={downvoted}
                  onClick={() => addVotes(downvoted ? 0 : -1)}
                />
              </>
            }
          />
        }
      >
        <div>
          <ShowClassification
            classifications={source.classifications}
            objId={source.id}
            taxonomyList={taxonomyList}
            shortened
            fontSize="0.95rem"
          />
        </div>
      </Tooltip>
      <ConfirmDeletionDialog
        deleteFunction={deleteClassifications}
        dialogOpen={dialogOpen}
        closeDialog={() => setDialogOpen(false)}
        resourceName="classifications"
      />
    </>
  );
});
RenderShowClassification.displayName = "RenderShowClassification";

const RenderShowLabelling = React.memo(({ source }: { source: any }) => {
  const [addSourceLabels] = useAddSourceLabelsMutation();
  const [deleteSourceLabels] = useDeleteSourceLabelsMutation();
  const { data: currentUser } = useGetProfileQuery();
  const labellerUsernames = (source.labellers ?? []).map(
    (s: any) => s.username,
  );
  const defaultChecked = labellerUsernames.includes(currentUser?.username);
  const [checked, setChecked] = useState(defaultChecked);

  useEffect(() => setChecked(defaultChecked), [defaultChecked]);

  const toggleLabelled = (check: boolean) => {
    setChecked(check);
    const data = { groupIds: (source.groups ?? []).map((g: any) => g.id) };
    if (check) addSourceLabels({ id: source.id, data });
    else deleteSourceLabels({ id: source.id, data });
  };

  return (
    <FormControlLabel
      control={
        <Checkbox
          checked={checked}
          onChange={(event) => toggleLabelled(event.target.checked)}
        />
      }
      label={`Labelled By:  ${labellerUsernames.join(",")}`}
    />
  );
});
RenderShowLabelling.displayName = "RenderShowLabelling";

// Module scope: defined inside the table it remounts the search input and drops focus.
const SourceTableToolbar = ({
  title,
  leading,
  searchBy,
  searchText,
  onSearchByChange,
  onSearchTextChange,
  onOpenFilter,
  onNewSource,
  onDownload,
  columnPickerOptions,
  onAddColumn,
  priorityMetrics,
  priorityMetricId,
  priorityScoredOnly,
  onPriorityMetricChange,
  onPriorityScoredOnlyChange,
}: any) => {
  const [columnAnchor, setColumnAnchor] = useState<HTMLElement | null>(null);

  return (
    <DataGridToolbar
      title={title}
      leading={leading}
      showExport={false}
      showQuickFilter={false}
    >
      {priorityMetrics?.length > 0 && (
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, mr: 0.5 }}>
          <Select
            size="small"
            displayEmpty
            value={priorityMetricId != null ? String(priorityMetricId) : ""}
            onChange={(event) => {
              const raw = event.target.value;
              onPriorityMetricChange(raw ? Number(raw) : null);
            }}
            inputProps={{
              "aria-label": "Sort by Priority",
              "data-testid": "priority-metric-select",
            }}
            sx={{ minWidth: "11rem", maxWidth: "18rem", fontSize: "0.875rem" }}
          >
            <MenuItem value="">Sort by Priority</MenuItem>
            {priorityMetrics.map((metric: PriorityMetric) => (
              <MenuItem key={metric.id} value={String(metric.id)}>
                <Tooltip
                  title={
                    metric.description
                      ? `${metric.origin}: ${metric.description}`
                      : metric.origin
                  }
                  placement="left"
                >
                  <span>{metric.display_name}</span>
                </Tooltip>
              </MenuItem>
            ))}
          </Select>
          {priorityMetricId != null && (
            <FormControlLabel
              sx={{ ml: 0, mr: 0 }}
              control={
                <Checkbox
                  size="small"
                  checked={priorityScoredOnly}
                  onChange={(event) =>
                    onPriorityScoredOnlyChange(event.target.checked)
                  }
                  slotProps={{
                    input: { "aria-label": "Scored only" },
                  }}
                />
              }
              label={
                <Box
                  component="span"
                  sx={{ fontSize: "0.8rem", whiteSpace: "nowrap" }}
                >
                  Scored only
                </Box>
              }
            />
          )}
        </Box>
      )}
      {columnPickerOptions.length > 0 && (
        <>
          <Tooltip title="Add an annotation or altdata column">
            <IconButton
              size="small"
              aria-label="Add column"
              data-testid="add-column-button"
              onClick={(event) => setColumnAnchor(event.currentTarget)}
            >
              <PlaylistAddIcon />
            </IconButton>
          </Tooltip>
          <Popover
            open={Boolean(columnAnchor)}
            anchorEl={columnAnchor}
            onClose={() => setColumnAnchor(null)}
            anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
          >
            <Box sx={{ padding: "0.75rem", width: "22rem" }}>
              <SearchableSelect
                options={columnPickerOptions}
                getOptionLabel={(o: any) => o.label}
                filterOptions={(opts: any, state: any) =>
                  filterColumnPickerOptions(opts, state.inputValue)
                }
                onChange={(_e: any, value: any) => {
                  if (!value) return;
                  onAddColumn(value.field);
                  setColumnAnchor(null);
                }}
                value={null}
                blurOnSelect
                clearOnBlur
                label="Add a column"
                placeholder="annotation or altdata field…"
                textFieldProps={{
                  autoFocus: true,
                  "data-testid": "add-column-picker",
                }}
              />
            </Box>
          </Popover>
        </>
      )}
      <Tooltip title="Filter Table">
        <IconButton
          size="small"
          data-testid="Filter Table-iconButton"
          onClick={onOpenFilter}
        >
          <FilterListIcon />
        </IconButton>
      </Tooltip>
      {onNewSource && (
        <Tooltip title="Add a source">
          <IconButton name="new_source" size="small" onClick={onNewSource}>
            <AddIcon />
          </IconButton>
        </Tooltip>
      )}
      {onDownload && (
        <Tooltip title="Download CSV">
          <IconButton
            size="small"
            aria-label="Download CSV"
            onClick={onDownload}
          >
            <DownloadIcon />
          </IconButton>
        </Tooltip>
      )}
      <TextField
        size="small"
        placeholder="Search"
        value={searchText}
        onChange={(event) => onSearchTextChange(event.target.value)}
        sx={{ width: "20rem" }}
        slotProps={{
          input: {
            startAdornment: (
              <InputAdornment position="start" sx={{ marginRight: 0 }}>
                <SearchIcon fontSize="small" sx={{ marginRight: "0.25rem" }} />
                <Select
                  variant="standard"
                  disableUnderline
                  value={searchBy}
                  onChange={(event) => onSearchByChange(event.target.value)}
                  sx={{
                    fontSize: "0.875rem",
                    "& .MuiSelect-select": { paddingY: 0 },
                  }}
                >
                  <MenuItem value="name">ID/IAU</MenuItem>
                  <MenuItem value="comment">Comment</MenuItem>
                </Select>
                <Divider
                  orientation="vertical"
                  flexItem
                  sx={{ marginX: "0.5rem", marginY: "0.25rem" }}
                />
              </InputAdornment>
            ),
            endAdornment: searchText ? (
              <InputAdornment position="end">
                <IconButton
                  size="small"
                  aria-label="Clear search"
                  onClick={() => onSearchTextChange("")}
                >
                  <ClearIcon fontSize="small" />
                </IconButton>
              </InputAdornment>
            ) : null,
          },
        }}
      />
    </DataGridToolbar>
  );
};

const TOOLBAR_SLOT = { toolbar: SourceTableToolbar };

interface SourceTableProps {
  sources: any[];
  title?: string;
  sourceStatus?: string;
  groupID?: number;
  paginateCallback: (...a: any[]) => any;
  pageNumber?: number;
  totalMatches?: number;
  numPerPage?: number;
  sortingCallback?: ((...a: any[]) => any) | null;
  downloadCallback?: ((...a: any[]) => any) | null;
  includeGcnStatus?: boolean;
  sourceInGcnFilter?: any;
  gcnEventDateobs?: string | null;
  fixedHeader?: boolean;
  isLoading?: boolean | undefined;
  initialPriorityMetricId?: number | null | undefined;
  initialPriorityScoredOnly?: boolean | undefined;
  initialFilterData?: Record<string, any> | null | undefined;
  initialSortData?:
    { name: string; direction: "asc" | "desc" } | null | undefined;
  onPriorityMetricChange?: ((metricId: number | null) => void) | undefined;
  movingObjects?: boolean;
  toolbarLeading?: ReactNode;
}

const SourceTable = ({
  sources,
  title = "Sources",
  sourceStatus = "saved",
  groupID,
  paginateCallback,
  pageNumber = 1,
  totalMatches = 0,
  numPerPage = 25,
  sortingCallback = null,
  downloadCallback = null,
  includeGcnStatus = false,
  sourceInGcnFilter = EMPTY_OBJECT,
  gcnEventDateobs = null,
  fixedHeader = false,
  isLoading,
  initialPriorityMetricId = null,
  initialPriorityScoredOnly = true,
  initialFilterData = null,
  initialSortData = null,
  onPriorityMetricChange,
  movingObjects = false,
  toolbarLeading,
}: SourceTableProps) => {
  const [acceptSaveRequest] = useAcceptSaveRequestMutation();
  const [declineSaveRequest] = useDeclineSaveRequestMutation();
  const { data: taxonomyList = EMPTY_ARRAY } = useGetTaxonomiesQuery();

  const isReadOnly = useIsReadOnly();
  const [searchBy, setSearchBy] = useState("name");
  const [searchText, setSearchText] = useState("");
  const [openNew, setOpenNew] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);

  const [openedRows, setOpenedRows] = useState<any[]>([]);
  const [sortModel, setSortModel] = useState<any[]>(() =>
    initialSortData?.name && initialSortData?.direction
      ? [{ field: initialSortData.name, sort: initialSortData.direction }]
      : [],
  );

  const [priorityMetricId, setPriorityMetricId] = useState<number | null>(
    initialPriorityMetricId ?? null,
  );
  const [priorityScoredOnly, setPriorityScoredOnly] = useState<boolean>(
    initialPriorityScoredOnly,
  );

  const [filterFormSubmitted, setFilterFormSubmitted] = useState(false);
  const [filterFormData, setFilterFormData] = useState<Record<string, any>>(
    () => {
      const base: Record<string, any> = { ...(initialFilterData ?? {}) };
      if (initialPriorityMetricId != null) {
        base["priorityMetricId"] = initialPriorityMetricId;
        base["priorityScoredOnly"] = initialPriorityScoredOnly;
      }
      return base;
    },
  );

  const [rowsPerPage, setRowsPerPage] = useState(numPerPage);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setRowsPerPage(numPerPage);
  }, [numPerPage]);

  const { data: gcnEvent } = useGetGcnEventQuery(gcnEventDateobs as string, {
    skip: !gcnEventDateobs,
  });
  const { data: sourcesingcn = EMPTY_ARRAY } = useGetSourcesInGcnQuery(
    {
      dateobs: gcnEvent?.dateobs as string,
      sourcesIDList: sources?.map((s: any) => s.id),
    },
    { skip: !includeGcnStatus || !gcnEvent?.dateobs || !sources },
  );
  const { data: tagOptions = EMPTY_ARRAY } = useGetTagOptionsQuery();
  const { data: annotationsInfo } = useGetAnnotationsInfoQuery(undefined);
  const { data: altdataInfo } = useGetAltdataInfoQuery();
  const { data: priorityMetrics = EMPTY_ARRAY } = useGetPriorityMetricsQuery();
  const selectedPriorityMetric = useMemo<PriorityMetric | null>(
    () =>
      priorityMetrics.find((m: PriorityMetric) => m.id === priorityMetricId) ??
      null,
    [priorityMetrics, priorityMetricId],
  );
  const initialSortSynced = useRef(initialPriorityMetricId == null);
  useEffect(() => {
    if (initialSortSynced.current || !selectedPriorityMetric) return;
    initialSortSynced.current = true;
    if (sortModel.length) return;
    setSortModel([
      {
        field: "priority",
        sort:
          selectedPriorityMetric.higher_is_better === false ? "asc" : "desc",
      },
    ]);
  }, [selectedPriorityMetric, sortModel]);
  const { data: currentUser } = useGetProfileQuery();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const savedAnnotationColumns: string[] = useMemo(
    () => (currentUser?.preferences as any)?.sourceTableAnnotationColumns || [],
    [currentUser],
  );
  const savedAltdataColumns: string[] = useMemo(
    () => (currentUser?.preferences as any)?.sourceTableAltdataColumns || [],
    [currentUser],
  );

  const [columnVisibilityModel, setColumnVisibilityModel] = useState<
    Record<string, boolean>
  >(() => {
    const hidden = [
      "alias",
      "origin",
      "ra",
      "dec",
      "ra_sex",
      "dec_sex",
      "l",
      "b",
      "labelling",
      "saved_by",
      "peak_mag",
      ...(movingObjects ? [] : ["latest_mag", "mpc_name"]),
    ];
    if (!includeGcnStatus) {
      hidden.push("host", "host_offset");
    }
    return hidden.reduce((acc: Record<string, boolean>, field) => {
      acc[field] = false;
      return acc;
    }, {});
  });

  useEffect(() => {
    if (sources) {
      setLoading(false);
    }
  }, [sources]);

  useEffect(() => {
    if (isLoading === false) {
      setLoading(false);
    }
  }, [isLoading]);

  const annotationColumnMeta = useMemo(
    () => buildAnnotationColumnMeta(annotationsInfo),
    [annotationsInfo],
  );
  const altdataColumnMeta = useMemo(
    () => buildAltdataColumnMeta(altdataInfo),
    [altdataInfo],
  );

  const columnPickerOptions = useMemo(
    () => buildColumnPickerOptions(annotationColumnMeta, altdataColumnMeta),
    [annotationColumnMeta, altdataColumnMeta],
  );

  const handleAddColumn = useCallback(
    (field: string) => {
      if (!field) return;
      if (field.startsWith("annotation.")) {
        if (savedAnnotationColumns.includes(field)) return;
        updateUserPreferences({
          sourceTableAnnotationColumns: [...savedAnnotationColumns, field],
        });
      } else if (field.startsWith("altdata.")) {
        if (savedAltdataColumns.includes(field)) return;
        updateUserPreferences({
          sourceTableAltdataColumns: [...savedAltdataColumns, field],
        });
      }
    },
    [savedAnnotationColumns, savedAltdataColumns, updateUserPreferences],
  );

  const handleColumnVisibilityModelChange = useCallback(
    (model: Record<string, boolean>) => {
      setColumnVisibilityModel(model);
      const prefs: Record<string, string[]> = {};
      const visibleAnnotation = savedAnnotationColumns.filter(
        (f) => model[f] !== false,
      );
      if (visibleAnnotation.length !== savedAnnotationColumns.length) {
        prefs["sourceTableAnnotationColumns"] = visibleAnnotation;
      }
      const visibleAltdata = savedAltdataColumns.filter(
        (f) => model[f] !== false,
      );
      if (visibleAltdata.length !== savedAltdataColumns.length) {
        prefs["sourceTableAltdataColumns"] = visibleAltdata;
      }
      if (Object.keys(prefs).length > 0) {
        updateUserPreferences(prefs);
      }
    },
    [savedAnnotationColumns, savedAltdataColumns, updateUserPreferences],
  );

  const currentSortOrder = () =>
    sortModel.length
      ? {
          name: SERVER_SORT_FIELD[sortModel[0].field] || sortModel[0].field,
          direction: sortModel[0].sort,
        }
      : {};

  useEffect(() => {
    const data: Record<string, any> = {
      ...filterFormData,
    };
    if (data["sourceID"]?.length > 0 && searchBy === "comment") {
      data["commentsFilter"] = data["sourceID"];
      delete data["sourceID"];
      if (isLoading === undefined) setLoading(true);
      paginateCallback(1, rowsPerPage, currentSortOrder(), data);
      setFilterFormData(data);
    } else if (data["commentsFilter"]?.length > 0 && searchBy === "name") {
      data["sourceID"] = data["commentsFilter"];
      delete data["commentsFilter"];
      if (isLoading === undefined) setLoading(true);
      paginateCallback(1, rowsPerPage, currentSortOrder(), data);
      setFilterFormData(data);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchBy]);

  const debouncedSearchText = useDebounced(searchText, 400);
  const appliedSearchText = useRef("");
  useEffect(() => {
    if (debouncedSearchText === appliedSearchText.current) return;
    appliedSearchText.current = debouncedSearchText;
    const data: Record<string, any> = { ...filterFormData };
    if (searchBy === "name") {
      if (debouncedSearchText) {
        data["sourceID"] = debouncedSearchText;
      } else {
        delete data["sourceID"];
      }
      delete data["commentsFilter"];
    } else {
      if (debouncedSearchText) {
        data["commentsFilter"] = debouncedSearchText;
      } else {
        delete data["commentsFilter"];
      }
      delete data["sourceID"];
    }
    if (isLoading === undefined) setLoading(true);
    paginateCallback(1, rowsPerPage, currentSortOrder(), data);
    setFilterFormData(data);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedSearchText]);

  const withPriorityParams = useCallback(
    (
      data: any,
      metricId: number | null = priorityMetricId,
      scoredOnly: boolean = priorityScoredOnly,
    ) => {
      const next = { ...(data ?? {}) };
      if (metricId != null) {
        next.priorityMetricId = metricId;
        next.priorityScoredOnly = scoredOnly;
      } else {
        delete next.priorityMetricId;
        delete next.priorityScoredOnly;
      }
      return next;
    },
    [priorityMetricId, priorityScoredOnly],
  );

  const handlePriorityMetricChange = (nextId: number | null) => {
    setPriorityMetricId(nextId);
    onPriorityMetricChange?.(nextId);
    const nextFilter = withPriorityParams(
      filterFormData,
      nextId,
      priorityScoredOnly,
    );
    setFilterFormData(nextFilter);
    if (isLoading === undefined) setLoading(true);
    if (nextId != null) {
      const metric = priorityMetrics.find(
        (m: PriorityMetric) => m.id === nextId,
      );
      const direction = metric?.higher_is_better === false ? "asc" : "desc";
      setSortModel([{ field: "priority", sort: direction }]);
      paginateCallback(
        1,
        rowsPerPage,
        { name: "priority", direction },
        nextFilter,
      );
    } else if (sortModel[0]?.field === "priority") {
      setSortModel([]);
      paginateCallback(1, rowsPerPage, {}, nextFilter);
    } else {
      paginateCallback(1, rowsPerPage, currentSortOrder(), nextFilter);
    }
  };

  const handlePriorityScoredOnlyChange = (checked: boolean) => {
    setPriorityScoredOnly(checked);
    const nextFilter = withPriorityParams(
      filterFormData,
      priorityMetricId,
      checked,
    );
    setFilterFormData(nextFilter);
    if (isLoading === undefined) setLoading(true);
    paginateCallback(1, rowsPerPage, currentSortOrder(), nextFilter);
  };

  const handlePaginationModelChange = (model: any) => {
    // The grid also emits this when clamping the page; refetching on no-ops loops.
    if (model.page === pageNumber - 1 && model.pageSize === rowsPerPage) {
      return;
    }
    setRowsPerPage(model.pageSize);
    if (isLoading === undefined) setLoading(true);
    paginateCallback(
      model.page + 1,
      model.pageSize,
      currentSortOrder(),
      filterFormData,
    );
  };

  const handleSortModelChange = (model: any) => {
    if (!sortingCallback) {
      return;
    }
    setSortModel(model);
    if (isLoading === undefined) setLoading(true);
    if (!model.length) {
      paginateCallback(1, rowsPerPage, {}, filterFormData);
      return;
    }
    const { field, sort } = model[0];
    sortingCallback(
      { name: SERVER_SORT_FIELD[field] || field, direction: sort },
      filterFormData,
    );
  };

  const toggleExpand = (id: any) => {
    setOpenedRows((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const navigate = useNavigate();

  const savedGroup = (source: any) =>
    groupID !== undefined
      ? source.groups?.find((g: any) => g.id === groupID)
      : // `source.groups` is frozen RTK Query data, so copy before sorting in place.
        [...(source.groups ?? [])]
          .sort((g1: any, g2: any) => (g1.saved_at < g2.saved_at ? -1 : 1))
          .pop();
  const getDate = (source: any) =>
    savedGroup(source)?.saved_at?.substring(0, 19);

  const columns = useMemo(() => {
    const sourceInGcn = (source: any) =>
      sourcesingcn.find((s: any) => s.obj_id === source.id);

    const renderMagnitude = (row: any, magKey: string, mjdKey: string) => {
      const photstats = row.photstats?.[0];
      if (!photstats?.[magKey]) return "No photometry";
      return (
        <Tooltip title={mjd_to_utc(photstats[mjdKey])}>
          <div>{photstats[magKey].toFixed(4)}</div>
        </Tooltip>
      );
    };

    const renderGcnStatus = ({ row }: any) => {
      const inGcn = sourceInGcn(row);
      let statusIcon = <QuestionMarkIcon color="primary" />;
      if (!inGcn) statusIcon = <PriorityHigh color="primary" />;
      else if (inGcn.status === "confirmed")
        statusIcon = <CheckIcon color={"green" as any} />;
      else if (inGcn.status === "rejected")
        statusIcon = <ClearIcon color="secondary" />;
      return (
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          {statusIcon}
          <ConfirmSourceInGCN
            dateobs={gcnEvent?.dateobs as string}
            localization_name={sourceInGcnFilter.localizationName}
            localization_cumprob={sourceInGcnFilter.localizationCumprob}
            source_id={row.id}
            start_date={sourceInGcnFilter.startDate}
            end_date={sourceInGcnFilter.endDate}
            sources_id_list={sources.map((s: any) => s.id)}
          />
        </Box>
      );
    };

    const cols: any[] = [
      {
        field: "__expand",
        headerName: "",
        width: 64,
        sortable: false,
        filterable: false,
        hideable: false,
        disableColumnMenu: true,
        colSpan: (_value: any, row: any) => (row.__detail ? 100 : 1),
        renderCell: (params: any) => {
          if (params.row.__detail) {
            return (
              <Suspense fallback={<CircularProgress color="secondary" />}>
                <SourceDetailPanel
                  source={params.row.__source}
                  groupID={groupID}
                  taxonomyList={taxonomyList}
                />
              </Suspense>
            );
          }
          const expanded = openedRows.includes(params.row.id);
          return (
            <IconButton
              id="expandable-button"
              size="small"
              aria-label="expand row"
              onClick={() => toggleExpand(params.row.id)}
            >
              {expanded ? (
                <KeyboardArrowDownIcon />
              ) : (
                <KeyboardArrowRightIcon />
              )}
            </IconButton>
          );
        },
      },
      {
        field: "id",
        headerName: "Source ID",
        minWidth: 190,
        renderCell: ({ value }: any) => (
          <MuiLink
            component={Link}
            to={`/source/${value}`}
            data-testid={value}
            target="_blank"
            rel="noopener noreferrer"
          >
            {value}
          </MuiLink>
        ),
      },
      ...(priorityMetricId != null
        ? [
            {
              field: "priority",
              headerName: selectedPriorityMetric?.display_name || "Priority",
              minWidth: 130,
              sortable: true,
              renderCell: ({ row }: any) => {
                const ps: SourcePriorityScore | null | undefined =
                  row.priority_score;
                if (!ps) return "—";
                const trend = getPriorityTrend(ps.score, ps.prev_score);
                const improved = isPriorityTrendImproved(
                  trend,
                  selectedPriorityMetric?.higher_is_better ?? true,
                );
                const color =
                  improved === true
                    ? "success"
                    : improved === false
                      ? "warning"
                      : "primary";
                const label = formatPriorityPillLabel(ps.score, ps.prev_score);
                const tooltipLines: string[] = [];
                if (ps.reason) tooltipLines.push(ps.reason);
                if (ps.prev_score != null) {
                  tooltipLines.push(
                    `Previous: ${formatPriorityScore(ps.prev_score)}`,
                  );
                }
                if (selectedPriorityMetric?.origin) {
                  tooltipLines.push(`Origin: ${selectedPriorityMetric.origin}`);
                }
                const fmtUtc = (ts: string) =>
                  `${String(ts).substring(0, 19).replace("T", " ")} UTC`;
                if (ps.modified) {
                  tooltipLines.push(`Updated: ${fmtUtc(ps.modified)}`);
                }
                if (ps.expires_at) {
                  tooltipLines.push(`Expires: ${fmtUtc(ps.expires_at)}`);
                }
                return (
                  <Tooltip
                    title={
                      tooltipLines.length > 0 ? (
                        <Box sx={{ whiteSpace: "pre-line" }}>
                          {tooltipLines.join("\n")}
                        </Box>
                      ) : (
                        ""
                      )
                    }
                  >
                    <Chip
                      size="small"
                      variant="outlined"
                      color={color}
                      label={label}
                      data-testid={`priority-score-pill-${row.id}`}
                    />
                  </Tooltip>
                );
              },
            },
          ]
        : []),
      ...(selectedPriorityMetric?.origin === ANOMALY_METRIC_ORIGIN &&
      selectedPriorityMetric.groups?.length === 1
        ? [
            {
              field: "anomaly_review",
              headerName: "Anomaly review",
              minWidth: 200,
              sortable: false,
              filterable: false,
              renderCell: ({ row, tabIndex }: any) =>
                !row.__detail && (
                  <AnomalyReviewCell
                    key={selectedPriorityMetric.id}
                    source={row}
                    metric={selectedPriorityMetric}
                    canReview={
                      !isReadOnly &&
                      !!currentUser?.permissions.includes("Annotate")
                    }
                    tabIndex={tabIndex}
                  />
                ),
            },
          ]
        : []),
      {
        field: "tns",
        headerName: "TNS",
        minWidth: 120,
        sortable: false,
        renderCell: ({ row }: any) =>
          row.tns_name && (
            <Box
              component="a"
              href={`https://www.wis-tns.org/object/${
                row.tns_name.trim().includes(" ")
                  ? row.tns_name.split(" ")[1]
                  : row.tns_name
              }`}
              target="_blank"
              rel="noopener noreferrer"
              sx={{ whiteSpace: "nowrap" }}
            >
              {row.tns_name}
            </Box>
          ),
      },
      {
        field: "alias",
        headerName: "Alias",
        minWidth: 90,
        renderCell: ({ row }: any) =>
          row.alias && (
            <Link to={`/source/${row.id}`}>
              {Array.isArray(row.alias)
                ? row.alias.map((name: any) => <div key={name}>{name}</div>)
                : row.alias}
            </Link>
          ),
      },
      {
        field: "origin",
        headerName: "Origin",
        minWidth: 90,
        renderCell: ({ row }: any) => (
          <Link to={`/source/${row.id}`}>{row.origin}</Link>
        ),
      },
      {
        field: "ra",
        headerName: "RA (deg)",
        minWidth: 100,
        valueFormatter: (value: number) => value?.toFixed(6),
      },
      {
        field: "dec",
        headerName: "Dec (deg)",
        minWidth: 100,
        valueFormatter: (value: number) => value?.toFixed(6),
      },
      {
        field: "ra_sex",
        headerName: "RA (hh:mm:ss)",
        minWidth: 120,
        valueGetter: (_value: any, row: any) =>
          row.ra == null ? null : ra_to_hours(row.ra),
      },
      {
        field: "dec_sex",
        headerName: "Dec (dd:mm:ss)",
        minWidth: 120,
        valueGetter: (_value: any, row: any) =>
          row.dec == null ? null : dec_to_dms(row.dec),
      },
      {
        field: "l",
        headerName: "l (deg)",
        minWidth: 90,
        valueGetter: (_value: any, row: any) => row.gal_lon?.toFixed(6),
      },
      {
        field: "b",
        headerName: "b (deg)",
        minWidth: 90,
        valueGetter: (_value: any, row: any) => row.gal_lat?.toFixed(6),
      },
      { field: "redshift", headerName: "Redshift", minWidth: 90, flex: 0.6 },
      {
        field: "tags",
        headerName: "Tags",
        minWidth: 150,
        sortable: false,
        renderHeader: () => (
          <ExpandableColumnHeader column="tags" label="Tags" />
        ),
        renderCell: ({ row }: any) => (
          <ExpandableCell
            column="tags"
            items={(row.tags ?? []).map((tag: any) => {
              const color =
                tagOptions.find((o: any) => o.id === tag.objtagoption_id)
                  ?.color || "#dddfe2";
              return (
                <Chip
                  key={tag.id}
                  label={tag.name}
                  size="small"
                  sx={{ bgcolor: color, color: getContrastColor(color) }}
                />
              );
            })}
          />
        ),
      },
      {
        field: "classification",
        headerName: "Classification",
        minWidth: 140,
        sortable: false,
        renderCell: ({ row }: any) => <RenderShowClassification source={row} />,
      },
      {
        field: "host",
        headerName: "Host",
        minWidth: 90,
        valueGetter: (_value: any, row: any) => row.host?.name,
      },
      {
        field: "host_offset",
        headerName: "Host Offset (arcsec)",
        minWidth: 120,
        valueFormatter: (value: number) => value?.toFixed(3),
      },
      {
        field: "labelling",
        headerName: "Labelling",
        minWidth: 120,
        renderCell: ({ row }: any) => <RenderShowLabelling source={row} />,
      },
      {
        field: "groups",
        headerName: "Groups",
        minWidth: 150,
        sortable: false,
        renderHeader: () => (
          <ExpandableColumnHeader column="groups" label="Groups" />
        ),
        renderCell: ({ row }: any) => (
          <ExpandableCell
            column="groups"
            items={(row.groups ?? [])
              .filter((group: any) => group.active)
              .map((group: any) => (
                <Chip
                  label={group.name}
                  title={group.name}
                  key={group.id}
                  size="small"
                  onClick={() => navigate(`/group/${group.id}`)}
                />
              ))}
          />
        ),
      },
      {
        field: "saved_at",
        headerName: "Saved at",
        minWidth: 170,
        valueGetter: (_value: any, row: any) => getDate(row),
        valueFormatter: (value: string) => value?.replace("T", " "),
      },
      {
        field: "saved_by",
        headerName: groupID ? "Saved To Group By" : "Last Saved By",
        minWidth: 120,
        sortable: false,
        valueGetter: (_value: any, row: any) =>
          savedGroup(row)?.saved_by?.username,
      },
      {
        field: "peak_mag",
        headerName: "Peak Magnitude",
        minWidth: 120,
        sortable: false,
        renderCell: ({ row }: any) =>
          renderMagnitude(row, "peak_mag_global", "peak_mjd_global"),
      },
      {
        field: "latest_mag",
        headerName: "Latest Magnitude",
        minWidth: 120,
        sortable: false,
        renderCell: ({ row }: any) =>
          renderMagnitude(row, "last_detected_mag", "last_detected_mjd"),
      },
      {
        field: "mpc_name",
        headerName: "MPC Name",
        minWidth: 120,
        sortable: false,
        renderCell: ({ value }: any) =>
          value && (
            <MuiLink
              href={sbdbUrl(value)}
              target="_blank"
              rel="noopener noreferrer"
              noWrap
            >
              {value}
            </MuiLink>
          ),
      },
      {
        field: "actions",
        headerName: "Actions",
        width: 130,
        sortable: false,
        renderCell: ({ row }: any) => (
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
            <DisplayPhotStats photstats={row.photstats?.[0]} />
            <FavoritesButton sourceID={row.id} />
            {!movingObjects && (
              <Tooltip title="Finding chart">
                <IconButton size="small" href={`/api/sources/${row.id}/finder`}>
                  <PictureAsPdfIcon />
                </IconButton>
              </Tooltip>
            )}
          </Box>
        ),
      },
    ];

    if (includeGcnStatus) {
      const insertAt = cols.findIndex((c) => c.field === "classification") + 1;
      cols.splice(
        insertAt,
        0,
        {
          field: "gcn_status",
          headerName: "GCN Status",
          minWidth: 110,
          renderCell: renderGcnStatus,
        },
        {
          field: "gcn_explanation",
          headerName: "Explanation",
          minWidth: 120,
          sortable: false,
          align: "center",
          valueGetter: (_value: any, row: any) => sourceInGcn(row)?.explanation,
        },
        {
          field: "gcn_notes",
          headerName: "Notes",
          minWidth: 120,
          sortable: false,
          align: "center",
          valueGetter: (_value: any, row: any) => sourceInGcn(row)?.notes,
        },
      );
    }

    if (sourceStatus === "requested") {
      cols.push({
        field: "save_decline",
        headerName: "Save/Decline",
        minWidth: 140,
        sortable: false,
        renderCell: ({ row }: any) => (
          <Box sx={{ display: "flex", gap: 0.5 }}>
            <Button
              secondary
              size="small"
              onClick={() =>
                acceptSaveRequest({ sourceID: row.id, groupID: groupID! })
              }
              data-testid={`saveSourceButton_${row.id}`}
            >
              Save
            </Button>
            <Button
              secondary
              size="small"
              onClick={() =>
                declineSaveRequest({ sourceID: row.id, groupID: groupID! })
              }
            >
              Ignore
            </Button>
          </Box>
        ),
      });
    }

    savedAnnotationColumns.forEach((field) => {
      const { origin, key } = originKeyForAnnotationField(
        field,
        annotationColumnMeta,
      );
      cols.push({
        field,
        headerName: `${key} (${origin})`,
        minWidth: 120,
        valueGetter: (_value: any, row: any) => {
          const ann = (row.annotations || []).find(
            (a: any) => a.origin === origin,
          );
          const value = ann?.data?.[key];
          return value === undefined ? null : getAnnotationValueString(value);
        },
      });
    });

    savedAltdataColumns.forEach((field) => {
      const key = altdataKeyForField(field, altdataColumnMeta);
      cols.push({
        field,
        headerName: `${key} (altdata)`,
        minWidth: 120,
        valueGetter: (_value: any, row: any) => {
          const value = row.altdata?.[key];
          return value === undefined || value === null
            ? null
            : getAnnotationValueString(value);
        },
      });
    });

    let shown = cols;
    if (movingObjects) {
      const track = (row: any) =>
        row.annotations?.find((a: any) => a.data?.track_id != null)?.data;
      const lead = ["mpc_name", "latest_mag"].map((field) =>
        cols.find((c) => c.field === field),
      );
      shown = [
        ...cols.slice(0, 2),
        lead[0],
        {
          field: "track",
          headerName: "Track",
          minWidth: 110,
          sortable: false,
          valueGetter: (_value: any, row: any) => track(row)?.track_id,
        },
        {
          field: "n_nights",
          headerName: "Nights",
          minWidth: 70,
          sortable: false,
          valueGetter: (_value: any, row: any) => track(row)?.n_nights,
        },
        {
          field: "arc_days",
          headerName: "Arc (days)",
          minWidth: 90,
          sortable: false,
          valueGetter: (_value: any, row: any) => track(row)?.arc_days,
          valueFormatter: (value: number) => value?.toFixed(1),
        },
        {
          field: "last_detected",
          headerName: "Last detected",
          minWidth: 150,
          sortable: false,
          valueGetter: (_value: any, row: any) =>
            row.photstats?.[0]?.last_detected_mjd,
          valueFormatter: (value: number) =>
            value && mjd_to_utc(value).slice(0, 16).replace("T", " "),
        },
        lead[1],
        ...cols
          .slice(2)
          .filter(
            (c) =>
              ![
                "tns",
                "redshift",
                "classification",
                "host",
                "host_offset",
                "labelling",
                "peak_mag",
                "latest_mag",
                "mpc_name",
              ].includes(c.field),
          ),
      ];
    }
    return shown.map((col) => (col.width ? col : { flex: 1, ...col }));
  }, [
    annotationColumnMeta,
    altdataColumnMeta,
    savedAnnotationColumns,
    savedAltdataColumns,
    navigate,
    taxonomyList,
    tagOptions,
    sourcesingcn,
    gcnEvent,
    sourceInGcnFilter,
    sources,
    groupID,
    includeGcnStatus,
    sourceStatus,
    openedRows,
    priorityMetricId,
    selectedPriorityMetric,
    isReadOnly,
    currentUser,
    movingObjects,
  ]);

  const displayRows = useMemo(() => {
    const out: any[] = [];
    (sources || []).forEach((source: any) => {
      out.push(source);
      if (openedRows.includes(source.id)) {
        out.push({
          id: `${source.id}__detail`,
          __detail: true,
          __source: source,
        });
      }
    });
    return out;
  }, [sources, openedRows]);

  // Must be stable: an inline literal makes the grid re-emit page changes in a loop.
  const paginationModel = useMemo(
    () => ({ page: pageNumber - 1, pageSize: rowsPerPage }),
    [pageNumber, rowsPerPage],
  );

  const activeToolbarSearchKey =
    searchBy === "name" ? "sourceID" : "commentsFilter";
  const filterChips = buildFilterChips(
    filterFormData,
    activeToolbarSearchKey,
    searchText,
  );

  const handleFilterSubmit = (formData: any) => {
    if (isLoading === undefined) setLoading(true);
    const nextFormData: any = { ...formData };
    if (
      !nextFormData.position?.ra &&
      !nextFormData.position?.dec &&
      !nextFormData.position?.radius
    ) {
      delete nextFormData.position;
    }

    const data: Record<string, any> = filterOutEmptyValues(nextFormData);

    if (nextFormData.requireDetections === false) {
      data["requireDetections"] = false;
    }

    if ("position" in data) {
      data["ra"] = data["position"].ra;
      data["dec"] = data["position"].dec;
      data["radius"] = data["position"].radius;
      delete data["position"];
    }

    if (searchText) {
      if (!data[activeToolbarSearchKey]) {
        data[activeToolbarSearchKey] = searchText;
      } else if (String(data[activeToolbarSearchKey]) !== searchText) {
        const nextSearch = String(data[activeToolbarSearchKey]);
        appliedSearchText.current = nextSearch;
        setSearchText(nextSearch);
      }
    }

    const merged = withPriorityParams(data);
    setFilterFormData(merged);
    paginateCallback(1, rowsPerPage, currentSortOrder(), merged);
    setFilterFormSubmitted(true);
    setFilterOpen(false);
  };

  const handleFilterChipDelete = (chipKey: string) => {
    const next: Record<string, any> = { ...filterFormData };
    if (chipKey === "position") {
      delete next["ra"];
      delete next["dec"];
      delete next["radius"];
    } else {
      delete next[chipKey];
      if (chipKey === "localizationDateobs") {
        delete next["localizationName"];
      } else if (chipKey === "spatialCatalogName") {
        delete next["spatialCatalogEntryName"];
      } else if (chipKey === "spatialCatalogEntryName") {
        delete next["spatialCatalogName"];
      }
    }
    if (chipKey === activeToolbarSearchKey) {
      appliedSearchText.current = "";
      setSearchText("");
    } else if (searchText && !next[activeToolbarSearchKey]) {
      next[activeToolbarSearchKey] = searchText;
    }
    const merged = withPriorityParams(next);
    setFilterFormData(merged);
    if (isLoading === undefined) setLoading(true);
    paginateCallback(1, rowsPerPage, currentSortOrder(), merged);
  };

  const handleDownload = () => {
    const joined = (values: any[] | undefined) => (values ?? []).join(";");
    downloadCallback?.().then((data: any) => {
      if (!data?.length) {
        return;
      }
      const head = [
        "id",
        "ra [deg]",
        "dec [deg]",
        "redshift",
        "classification",
        "probability",
        "annotation origin",
        "annotation origin key-value pair count",
        "annotation key",
        "annotation value",
        "groups",
        "Saved at",
        "Alias",
        "Origin",
        "TNS",
      ];
      if (includeGcnStatus) {
        head.push("GCN Status", "Explanation", "Notes");
      }
      if (priorityMetricId != null) {
        head.push("Priority Score", "Priority Reason");
      }

      const csvCell = (value: any) =>
        `"${String(value ?? "").replace(/"/g, '""')}"`;

      const rows = data.map((x: any) => {
        const annotations = x.annotations ?? [];
        const cells = [
          x.id,
          x.ra,
          x.dec,
          x.redshift,
          joined(x.classifications?.map((c: any) => c.classification)),
          joined(x.classifications?.map((c: any) => c.probability)),
          joined(annotations.map((a: any) => a.origin)),
          joined(annotations.map((a: any) => Object.keys(a.data).length)),
          joined(annotations.flatMap((a: any) => Object.keys(a.data))),
          joined(annotations.flatMap((a: any) => Object.values(a.data))),
          joined(x.groups?.map((g: any) => g.name)),
          getDate(x),
          Array.isArray(x.alias) ? joined(x.alias) : x.alias,
          x.origin,
          x.tns_name,
        ];
        if (includeGcnStatus) {
          cells.push(x.gcn?.status, x.gcn?.explanation, x.gcn?.notes);
        }
        if (priorityMetricId != null) {
          cells.push(x.priority_score?.score, x.priority_score?.reason);
        }
        return cells.map(csvCell).join(",");
      });

      const result = `${head.map(csvCell).join(",")}\n${rows.join("\n")}`;
      download(result, "text/csv;charset=utf-8;", "sources.csv");
    });
  };

  const toolbarSlotProps = {
    toolbar: {
      title,
      leading: toolbarLeading,
      searchBy,
      searchText,
      onSearchByChange: setSearchBy,
      onSearchTextChange: setSearchText,
      onOpenFilter: () => {
        setFilterFormSubmitted(false);
        setFilterOpen(true);
      },
      onNewSource: isReadOnly ? null : () => setOpenNew(true),
      onDownload: downloadCallback ? handleDownload : null,
      columnPickerOptions,
      onAddColumn: handleAddColumn,
      priorityMetrics,
      priorityMetricId,
      priorityScoredOnly,
      onPriorityMetricChange: handlePriorityMetricChange,
      onPriorityScoredOnlyChange: handlePriorityScoredOnlyChange,
    },
  };

  return (
    <>
      <Box
        data-testid={`source_table_${title}`}
        sx={{
          display: "flex",
          flexDirection: "column",
          width: "100%",
          height: fixedHeader ? FULL_PAGE_HEIGHT : "65vh",
        }}
      >
        {filterChips.length > 0 && (
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, mb: 1 }}>
            {filterChips.map((chip) => (
              <Chip
                key={chip.key}
                label={chip.label}
                size="small"
                onDelete={() => handleFilterChipDelete(chip.key)}
              />
            ))}
          </Box>
        )}
        <StyledDataGrid
          rows={displayRows}
          columns={columns}
          loading={isLoading ?? loading}
          getRowHeight={() => "auto"}
          columnVisibilityModel={columnVisibilityModel}
          onColumnVisibilityModelChange={handleColumnVisibilityModelChange}
          paginationMode="server"
          sortingMode="server"
          rowCount={totalMatches}
          paginationModel={paginationModel}
          onPaginationModelChange={handlePaginationModelChange}
          sortModel={sortModel}
          onSortModelChange={handleSortModelChange}
          disableColumnFilter
          // Keeps all columns mounted so colSpan on the detail row works.
          columnBufferPx={3000}
          slots={TOOLBAR_SLOT}
          slotProps={toolbarSlotProps}
          showToolbar
          sx={{ flex: 1, minHeight: 0 }}
        />
      </Box>
      <Dialog open={filterOpen} onClose={() => setFilterOpen(false)} fullWidth>
        <DialogContent>
          {filterFormSubmitted ? (
            <Box sx={{ mt: 2, display: "flex", alignItems: "center", gap: 1 }}>
              <InfoIcon /> Filters submitted to server!
            </Box>
          ) : (
            <Suspense fallback={<CircularProgress color="secondary" />}>
              <SourceTableFilterForm
                handleFilterSubmit={handleFilterSubmit}
                initialValues={filterFormData}
              />
            </Suspense>
          )}
        </DialogContent>
      </Dialog>
      <Dialog open={openNew} onClose={() => setOpenNew(false)} maxWidth="md">
        <DialogContent dividers>
          <Suspense fallback={<CircularProgress color="secondary" />}>
            <NewSource onClose={() => setOpenNew(false)} />
          </Suspense>
        </DialogContent>
      </Dialog>
    </>
  );
};

export default SourceTable;
