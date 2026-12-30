import { useEffect, useRef, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import type { Control, FieldErrors } from "react-hook-form";
import { useSearchParams } from "react-router-dom";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Collapse from "@mui/material/Collapse";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ExpandLessIcon from "@mui/icons-material/ExpandLess";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import CloseIcon from "@mui/icons-material/Close";
import RestartAltIcon from "@mui/icons-material/RestartAlt";
import SearchIcon from "@mui/icons-material/Search";
import StarIcon from "@mui/icons-material/Star";
import { DateTimePicker } from "@mui/x-date-pickers/DateTimePicker";

import { showNotification } from "baselayer/components/Notifications";

import { pickParams } from "../../API";
import { useAppDispatch } from "../../types/hooks";
import type { Group } from "../../types";
import {
  setCandidatesAnnotationSortOptions,
  useAnnotationsInfoForGroups,
} from "../../ducks/candidate/candidates";
import { useGetFiltersQuery } from "../../ducks/filter";
import { useLazyGetGcnEventQuery } from "../../ducks/gcnEvent";
import { useGetGcnEventsQuery } from "../../ducks/gcnEvents";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetProfileQuery } from "../../ducks/profile";
import Button from "../Button";
import FormValidationError from "../FormValidationError";
import SearchableSelect from "../SearchableSelect";
import ClassificationSelect from "../classification/ClassificationSelect";
import { useFavoriteLocalizations } from "../gcn/favoriteLocalizations";
import type { FavoriteLocalization } from "../gcn/favoriteLocalizations";
import CandidatesPreferences from "./CandidatesPreferences";
import { filterAnnotationOrigins } from "./annotationSortOptions";
import {
  FilterSelect,
  FormTextField,
  GroupSelect,
  Section,
  SwitchField,
  annotationKeys,
  column,
  gcnNumberFields,
  savedStatusSelectOptions,
  scanFilters,
  sortingOrderLabels,
  twoColumns,
  useScanGroups,
} from "./scanFormFields";
import type { ScanView } from "./scanFormFields";

dayjs.extend(utc);

const sameForOneGroup = ["savedToAllSelected", "notSavedToAllSelected"];

const GCN_CROSSMATCH_ORIGIN = "GCN-crossmatch";

const isFilled = (value: any) => value !== "" && value != null;

const defaultDates = (timeRange?: string) => {
  const endDate = new Date();
  endDate.setSeconds(0, 0);
  const startDate = new Date(endDate);
  if (timeRange)
    startDate.setHours(startDate.getHours() - parseInt(timeRange, 10));
  else startDate.setDate(startDate.getDate() - 1);
  return { startDate, endDate: timeRange ? endDate : null };
};

const formValues = (profile: any) => ({
  ...defaultDates(profile?.timeRange),
  ...(profile?.startDate !== undefined && { startDate: profile.startDate }),
  ...(profile?.endDate !== undefined && { endDate: profile.endDate }),
  groupIDs: profile?.groupIDs || [],
  filterIDs: profile?.filterIDs || [],
  savedStatus: profile?.savedStatus || "all",
  savedGroupIDs: profile?.savedGroupIDs || [],
  rejectedStatus: profile?.rejectedStatus || "show",
  redshiftMinimum: profile?.redshiftMinimum || "",
  redshiftMaximum: profile?.redshiftMaximum || "",
  classifications: profile?.classifications || [],
  classificationsWith: profile?.classificationsWith !== false,
  ...Object.fromEntries(
    gcnNumberFields.map(({ name }) => [name, profile?.[name] ?? ""]),
  ),
  gcneventid: "",
  localizationid: "",
  localizationCumprob: 0.95,
  firstDetectionAfter: "",
  lastDetectionBefore: "",
  numberDetections: 1,
  requireDetections: true,
  excludeForcedPhotometry: false,
  filterOrigin: profile?.filterOrigin || null,
  filterKey: profile?.filterKey || null,
  filterValue: profile?.filterValue ?? "",
  filterMin: profile?.filterMin ?? "",
  filterMax: profile?.filterMax ?? "",
  sortingOrigin: profile?.sortingOrigin || null,
  sortingKey: profile?.sortingKey || null,
  sortingOrder: profile?.sortingOrder || null,
});

const parseIdList = (params: URLSearchParams, key: string) =>
  (params.get(key) ?? "")
    .split(",")
    .map(Number)
    .filter((id) => Number.isInteger(id) && id > 0);

const parseDateParam = (value: string | null) => {
  if (!value) return undefined;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? undefined : parsed;
};

const validSavedStatuses = new Set(
  savedStatusSelectOptions.map((option) => option.value),
);

const URL_SCAN_KEYS = [
  "groupIDs",
  "filterIDs",
  "timeRange",
  "startDate",
  "endDate",
  "savedStatus",
  "savedGroupIDs",
  "rejectedStatus",
  "classifications",
  "redshiftMinimum",
  "redshiftMaximum",
  "filterOrigin",
  "sortingOrigin",
  "scanMode",
  "pageNumber",
  ...gcnNumberFields.map(({ name }) => name),
];

export const hasUrlScanParams = (params: URLSearchParams) =>
  URL_SCAN_KEYS.some((key) => params.has(key));

// A link like /candidates?groupIDs=1,2&filterIDs=3&timeRange=168 or a persisted
// scan URL opens directly to that search state.
const linkedProfile = (params: URLSearchParams) => {
  if (!hasUrlScanParams(params)) return null;
  const groupIDs = parseIdList(params, "groupIDs");
  const filterIDs = parseIdList(params, "filterIDs");
  const savedStatusParam = params.get("savedStatus");
  const savedStatus =
    savedStatusParam && validSavedStatuses.has(savedStatusParam)
      ? savedStatusParam
      : undefined;
  const savedGroupIDs = parseIdList(params, "savedGroupIDs");
  const rejectedStatus =
    params.get("rejectedStatus") === "hide" ? "hide" : undefined;
  const classifications = params.getAll("classifications").filter(Boolean);
  const classificationsWith = params.get("classificationsWith") !== "false";
  const startDate = parseDateParam(params.get("startDate"));
  const endDate = parseDateParam(params.get("endDate"));
  const sortingOrderParam = params.get("sortingOrder");
  const sortingOrder =
    sortingOrderParam === "asc" || sortingOrderParam === "desc"
      ? sortingOrderParam
      : null;
  const rawPage = Number(params.get("pageNumber"));
  const pageNumber = Number.isInteger(rawPage) && rawPage > 1 ? rawPage : 1;
  const scanView: ScanView | undefined =
    params.get("scanMode") === "moving" ? "moving" : undefined;

  return {
    groupIDs,
    filterIDs,
    timeRange: params.get("timeRange") ?? undefined,
    ...(startDate !== undefined && {
      startDate,
      endDate: endDate ?? null,
    }),
    ...(startDate === undefined && endDate !== undefined && { endDate }),
    ...(savedStatus && { savedStatus }),
    ...(savedGroupIDs.length > 0 && { savedGroupIDs }),
    ...(rejectedStatus && { rejectedStatus }),
    ...(classifications.length > 0 && {
      classifications,
      classificationsWith,
    }),
    redshiftMinimum: params.get("redshiftMinimum") ?? "",
    redshiftMaximum: params.get("redshiftMaximum") ?? "",
    ...Object.fromEntries(
      gcnNumberFields.map(({ name }) => [name, params.get(name) ?? ""]),
    ),
    filterOrigin: params.get("filterOrigin") || null,
    filterKey: params.get("filterKey") || null,
    filterValue: params.get("filterValue") ?? "",
    filterMin: params.get("filterMin") ?? "",
    filterMax: params.get("filterMax") ?? "",
    sortingOrigin: params.get("sortingOrigin") || null,
    sortingKey: params.get("sortingKey") || null,
    sortingOrder,
    ...(scanView && { scanView }),
    pageNumber,
  };
};

const buildScanUrlParams = (
  formData: any,
  filterIDs: number[],
  savedGroupIDs: number[],
  showSavedGroups: boolean,
  sorting: { origin: string; key: string; order: string } | null,
  scanMode: ScanView,
  pageNumber: number,
) => {
  const params = new URLSearchParams();
  if (formData.groupIDs?.length > 0) {
    params.set("groupIDs", formData.groupIDs.join(","));
  }
  if (filterIDs.length > 0) {
    params.set("filterIDs", filterIDs.join(","));
  }
  if (
    formData.startDate instanceof Date &&
    !Number.isNaN(formData.startDate.getTime())
  ) {
    params.set("startDate", formData.startDate.toISOString());
  }
  if (
    formData.endDate instanceof Date &&
    !Number.isNaN(formData.endDate.getTime())
  ) {
    params.set("endDate", formData.endDate.toISOString());
  }
  if (formData.savedStatus && formData.savedStatus !== "all") {
    params.set("savedStatus", formData.savedStatus);
  }
  if (showSavedGroups && savedGroupIDs.length > 0) {
    params.set("savedGroupIDs", savedGroupIDs.join(","));
  }
  if (formData.rejectedStatus === "hide") {
    params.set("rejectedStatus", "hide");
  }
  if (formData.classifications?.length > 0) {
    formData.classifications.forEach((classification: string) =>
      params.append("classifications", classification),
    );
    if (formData.classificationsWith === false) {
      params.set("classificationsWith", "false");
    }
  }
  if (isFilled(formData.redshiftMinimum)) {
    params.set("redshiftMinimum", String(formData.redshiftMinimum));
  }
  if (isFilled(formData.redshiftMaximum)) {
    params.set("redshiftMaximum", String(formData.redshiftMaximum));
  }
  gcnNumberFields.forEach(({ name }) => {
    if (isFilled(formData[name])) {
      params.set(name, String(formData[name]));
    }
  });
  if (formData.filterOrigin && formData.filterKey) {
    params.set("filterOrigin", formData.filterOrigin);
    params.set("filterKey", formData.filterKey);
    if (isFilled(formData.filterValue)) {
      params.set("filterValue", String(formData.filterValue));
    } else if (isFilled(formData.filterMin) && isFilled(formData.filterMax)) {
      params.set("filterMin", String(formData.filterMin));
      params.set("filterMax", String(formData.filterMax));
    }
  }
  if (sorting?.origin && sorting?.key && sorting?.order) {
    params.set("sortingOrigin", sorting.origin);
    params.set("sortingKey", sorting.key);
    params.set("sortingOrder", sorting.order);
  }
  if (scanMode === "moving") {
    params.set("scanMode", "moving");
  }
  if (pageNumber > 1) {
    params.set("pageNumber", String(pageNumber));
  }
  return params;
};

// "true"/"false" become booleans: the endpoint casts the stored value to boolean for those.
const buildAnnotationFilter = (f: any) => {
  if (!f.filterOrigin || !f.filterKey) return null;
  const filter = { origin: f.filterOrigin, key: f.filterKey };
  if (isFilled(f.filterValue)) {
    const value = String(f.filterValue);
    const lowered = value.trim().toLowerCase();
    const parsed =
      lowered === "true" ? true : lowered === "false" ? false : value;
    return JSON.stringify({ ...filter, value: parsed });
  }
  return isFilled(f.filterMin) && isFilled(f.filterMax)
    ? JSON.stringify({
        ...filter,
        min: String(f.filterMin),
        max: String(f.filterMax),
      })
    : null;
};

interface FormCheckboxProps {
  name: string;
  control: Control<any>;
  label: string;
  tooltip: string;
}

const FormCheckbox = ({ name, control, label, tooltip }: FormCheckboxProps) => (
  <Tooltip title={tooltip}>
    <FormControlLabel
      label={label}
      control={
        <Controller
          name={name}
          control={control}
          render={({ field }) => (
            <Checkbox
              checked={Boolean(field.value)}
              onChange={(event) => field.onChange(event.target.checked)}
            />
          )}
        />
      }
    />
  </Tooltip>
);

interface FilterCandidateListProps {
  setFilterGroups: (groups: Group[]) => void;
  numPerPage: number;
  setSearchParams: (params: Record<string, any>) => void;
  scanView: ScanView;
  setScanView: (view: ScanView) => void;
  syncUrlParams: (params: URLSearchParams) => void;
  defaultGroupIDs?: number[] | undefined;
  embedded?: boolean | undefined;
}

const FilterCandidateList = ({
  setFilterGroups,
  numPerPage,
  setSearchParams,
  scanView,
  setScanView,
  syncUrlParams,
  defaultGroupIDs,
  embedded = false,
}: FilterCandidateListProps) => {
  const dispatch = useAppDispatch();
  const { data: allFilters = [], isLoading: filtersLoading } =
    useGetFiltersQuery();
  const { data: groups } = useGetGroupsQuery();
  const userAccessibleGroups = groups?.userAccessible ?? [];
  const { data: userProfile } = useGetProfileQuery();
  const { scanningProfiles = [], useAMPM } = (userProfile?.preferences ??
    {}) as any;
  const defaultScanningProfile = scanningProfiles.find(
    (profile: any) => profile.default,
  );

  const [searchParams] = useSearchParams();
  const [linkProfile] = useState<any>(
    () =>
      (!embedded ? linkedProfile(searchParams) : null) ??
      (defaultGroupIDs?.length ? { groupIDs: defaultGroupIDs } : null),
  );
  const [selectedScanningProfile, setSelectedScanningProfile] = useState<any>(
    linkProfile ?? defaultScanningProfile,
  );
  const [initialPageNumber, setInitialPageNumber] = useState<number>(
    linkProfile?.pageNumber ?? 1,
  );
  const [submittedGroupIDs, setSubmittedGroupIDs] = useState<number[]>(
    selectedScanningProfile?.groupIDs ?? [],
  );
  const [gcnEventsParams, setGcnEventsParams] = useState<Record<string, any>>(
    {},
  );
  const [moreFiltersOpen, setMoreFiltersOpen] = useState(false);
  const [searchCount, setSearchCount] = useState(0);
  const [searchedFiltersKey, setSearchedFiltersKey] = useState("");

  const [gcnEvent, setGcnEvent] = useState<any>(null);
  const { data: gcnEvents } = useGetGcnEventsQuery(gcnEventsParams) as {
    data: any;
  };
  // An event loaded from a favorite is often not among the searched ones.
  const gcnEventOptions =
    gcnEvent &&
    !(gcnEvents?.events || []).some((e: any) => e.id === gcnEvent.id)
      ? [gcnEvent, ...(gcnEvents?.events || [])]
      : gcnEvents?.events || [];
  const [fetchGcnEvent] = useLazyGetGcnEventQuery();
  const { favorites: favoriteLocalizations, removeFavorite } =
    useFavoriteLocalizations();

  const {
    handleSubmit,
    getValues,
    control,
    reset,
    formState: { errors },
  } = useForm<any>({ defaultValues: formValues(selectedScanningProfile) });
  const resetFields = (values: Record<string, any>) =>
    reset({ ...getValues(), ...values });

  const values = useWatch({ control });
  const groupIDs: number[] = values.groupIDs ?? [];
  const scanGroups = useScanGroups(groupIDs);
  const selectableFilters = scanFilters(allFilters, groupIDs);
  const availableAnnotationsInfo = useAnnotationsInfoForGroups(groupIDs);
  const showCrossmatchCuts =
    Boolean(availableAnnotationsInfo?.[GCN_CROSSMATCH_ORIGIN]) ||
    gcnNumberFields.some(({ name }) => isFilled(values[name]));
  // a profile can keep groups the user has since lost access to
  const savedGroupIDs: number[] = (values.savedGroupIDs ?? []).filter(
    (id: number) => userAccessibleGroups.some((group) => group.id === id),
  );
  const showSavedGroups = values.savedStatus?.endsWith("Selected");
  const savedStatusOptions = savedStatusSelectOptions.filter(
    ({ value }) =>
      (savedGroupIDs.length || groupIDs.length) !== 1 ||
      !sameForOneGroup.includes(value) ||
      value === values.savedStatus,
  );
  const annotationOrigins = Object.keys(availableAnnotationsInfo ?? {});
  const activeFilterCount = [
    values.savedStatus !== "all",
    values.rejectedStatus === "hide",
    values.classifications?.length > 0,
    isFilled(values.redshiftMinimum) || isFilled(values.redshiftMaximum),
    isFilled(values.gcneventid),
    gcnNumberFields.some(({ name }) => isFilled(values[name])),
    isFilled(values.filterOrigin),
    isFilled(values.sortingOrigin),
  ].filter(Boolean).length;

  const selectGroups = (ids: number[]) =>
    setFilterGroups(
      userAccessibleGroups.filter((group) => ids.includes(group.id)),
    );

  const resetForm = () => {
    reset(formValues(selectedScanningProfile));
    setScanView(selectedScanningProfile?.scanView ?? "objects");
    setGcnEvent(null);
    const nextGroupIDs = selectedScanningProfile?.groupIDs || [];
    setSubmittedGroupIDs(nextGroupIDs);
    selectGroups(nextGroupIDs);
  };

  // Hydrate the default scanning profile once on initial profile load so later
  // preference updates (e.g. toggling "Cards open on") never wipe custom filters.
  const hydratedDefaultProfile = useRef(
    Boolean(linkProfile || defaultScanningProfile),
  );
  useEffect(() => {
    if (hydratedDefaultProfile.current || !userProfile) return;
    hydratedDefaultProfile.current = true;
    if (defaultScanningProfile) {
      setSelectedScanningProfile(defaultScanningProfile);
    }
  }, [userProfile, defaultScanningProfile]);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(resetForm, [selectedScanningProfile]);

  useEffect(() => {
    selectGroups(submittedGroupIDs);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groups]);

  const selectGcnEvent = (event: any) => {
    const dateobs = event && dayjs.utc(event.dateobs);
    setGcnEvent(event);
    resetFields({
      gcneventid: event?.id ?? "",
      localizationid: event?.localizations[0]?.id ?? "",
      firstDetectionAfter: dateobs ? dateobs.format("YYYY-MM-DD HH:mm:ss") : "",
      lastDetectionBefore: dateobs
        ? dateobs.add(7, "day").format("YYYY-MM-DD HH:mm:ss")
        : "",
      numberDetections: 1,
      localizationCumprob: 0.95,
    });
  };

  const selectFavoriteLocalization = async (favorite: FavoriteLocalization) => {
    try {
      const event: any = await fetchGcnEvent(favorite.dateobs, true).unwrap();
      if (!event?.localizations?.some((l: any) => l.id === favorite.id)) {
        dispatch(
          showNotification(
            `Skymap ${favorite.localization_name} no longer exists`,
            "warning",
          ),
        );
        removeFavorite(favorite.id);
        return;
      }
      selectGcnEvent(event);
      resetFields({ localizationid: favorite.id });
    } catch (error: any) {
      // the baseQuery shows the error; a 404 means the event was deleted
      if (error?.status === 404) removeFavorite(favorite.id);
    }
  };

  const validateDates = () => {
    const { startDate, endDate } = getValues();
    return !startDate || !endDate || startDate <= endDate;
  };

  const validateAnnotationFilter = () => {
    const f = getValues();
    if (!f.filterOrigin) return true;
    if (!f.filterKey) return false;
    return isFilled(f.filterValue)
      ? !isFilled(f.filterMin) && !isFilled(f.filterMax)
      : isFilled(f.filterMin) && isFilled(f.filterMax);
  };

  const validateSorting = () => {
    const f = getValues();
    return (
      f.sortingOrigin === null ||
      (f.sortingKey !== null && f.sortingOrder !== null)
    );
  };

  const onSubmit = (formData: any) => {
    const filterIDs = formData.filterIDs.filter((id: number) =>
      selectableFilters.some((f: any) => f.id === id),
    );
    const sorting = formData.sortingOrigin
      ? {
          origin: formData.sortingOrigin,
          key: formData.sortingKey,
          order: formData.sortingOrder,
        }
      : null;
    dispatch(setCandidatesAnnotationSortOptions(sorting));
    const searchedFilters =
      filterIDs.length > 0
        ? selectableFilters.filter((f: any) => filterIDs.includes(f.id))
        : allFilters.filter((f: any) => formData.groupIDs.includes(f.group_id));
    const searchedKey = searchedFilters.map((f: any) => f.id).join(",");
    let effectiveScanView = scanView;
    if (searchedKey !== searchedFiltersKey) {
      setSearchedFiltersKey(searchedKey);
      effectiveScanView =
        selectedScanningProfile?.scanView === "moving" ||
        (searchedFilters.length > 0 &&
          searchedFilters.every((f: any) => f.moving_objects))
          ? "moving"
          : "objects";
      setScanView(effectiveScanView);
    }
    const pageNumber = initialPageNumber;
    if (initialPageNumber !== 1) setInitialPageNumber(1);
    setSearchCount(searchCount + 1);
    setMoreFiltersOpen(false);
    const targetGroupIDs =
      filterIDs.length > 0
        ? selectableFilters
            .filter((f: any) => filterIDs.includes(f.id))
            .map((f: any) => f.group_id)
        : formData.groupIDs;
    setSubmittedGroupIDs(targetGroupIDs);
    selectGroups(targetGroupIDs);
    syncUrlParams(
      buildScanUrlParams(
        formData,
        filterIDs,
        savedGroupIDs,
        showSavedGroups,
        sorting,
        effectiveScanView,
        pageNumber,
      ),
    );
    setSearchParams({
      pageNumber,
      numPerPage,
      stackLinkedObjs: true,
      savedStatus: formData.savedStatus,
      savedGroupIDs: showSavedGroups ? savedGroupIDs : undefined,
      ...(filterIDs.length > 0
        ? { filterIDs }
        : { groupIDs: formData.groupIDs }),
      listNameReject:
        formData.rejectedStatus === "hide" ? "rejected_candidates" : undefined,
      startDate: formData.startDate?.toISOString(),
      endDate: formData.endDate?.toISOString(),
      [formData.classificationsWith
        ? "classifications"
        : "classificationsReject"]: formData.classifications,
      minRedshift: formData.redshiftMinimum,
      maxRedshift: formData.redshiftMaximum,
      ...pickParams(
        formData,
        gcnNumberFields.map(({ name }) => name),
      ),
      ...((formData.gcneventid || formData.localizationid) && {
        localizationDateobs: gcnEvent?.dateobs,
        localizationName: gcnEvent?.localizations?.find(
          (l: any) => l.id === formData.localizationid,
        )?.localization_name,
        ...pickParams(formData, [
          "localizationCumprob",
          "firstDetectionAfter",
          "lastDetectionBefore",
          "numberDetections",
          "requireDetections",
          "excludeForcedPhotometry",
        ]),
      }),
      sortByAnnotationOrigin: sorting?.origin,
      sortByAnnotationKey: sorting?.key,
      sortByAnnotationOrder: sorting?.order,
      annotationFilterList: buildAnnotationFilter(formData),
      _searchCount: searchCount + 1,
    });
  };

  const onInvalid = (invalid: FieldErrors) => {
    if (
      invalid["filterOrigin"] ||
      invalid["sortingOrigin"] ||
      invalid["sortingKey"]
    )
      setMoreFiltersOpen(true);
  };

  const submit = handleSubmit(onSubmit, onInvalid);

  const autoSearched = useRef(false);
  useEffect(() => {
    if (autoSearched.current || !groups || !userProfile || filtersLoading)
      return;
    const startProfile = linkProfile ?? defaultScanningProfile;
    if (selectedScanningProfile !== startProfile) return;
    autoSearched.current = true;
    if (linkProfile || startProfile?.groupIDs?.length) submit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groups, userProfile, filtersLoading, selectedScanningProfile]);

  return (
    <>
      <Paper
        component="form"
        variant="outlined"
        onSubmit={submit}
        sx={{ p: 1.5, pb: 0.5 }}
      >
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 1.5,
          }}
        >
          {scanningProfiles.length > 0 && (
            <TextField
              select
              size="small"
              label="Scanning profile"
              data-testid="scanningProfileSelect"
              value={selectedScanningProfile?.name ?? ""}
              onChange={(event) => {
                setInitialPageNumber(1);
                setSelectedScanningProfile(
                  scanningProfiles.find(
                    (p: any) => p.name === event.target.value,
                  ) ?? null,
                );
              }}
              sx={{ width: { xs: "100%", sm: 170 } }}
            >
              <MenuItem value="">None</MenuItem>
              {scanningProfiles.map((profile: any) => (
                <MenuItem key={profile.name} value={profile.name}>
                  {profile.name}
                </MenuItem>
              ))}
            </TextField>
          )}
          {[
            ["startDate", "Start (Local Time)"],
            ["endDate", "End (Local Time)"],
          ].map(([name, label]) => (
            <Controller
              key={name}
              name={name as string}
              control={control}
              rules={{ validate: validateDates }}
              render={({ field: { onChange, value } }) => (
                <DateTimePicker
                  value={value}
                  onChange={(newValue: Date | null) => {
                    newValue?.setSeconds(0, 0);
                    onChange(newValue);
                  }}
                  label={label}
                  ampm={useAMPM}
                  slotProps={{
                    textField: {
                      size: "small",
                      error: Boolean(errors["startDate"] || errors["endDate"]),
                      sx: { width: { xs: "100%", sm: 225 } },
                    },
                  }}
                />
              )}
            />
          ))}
          <Controller
            name="groupIDs"
            control={control}
            render={({ field }) => (
              <GroupSelect
                groups={scanGroups}
                value={field.value}
                onChange={field.onChange}
                checkboxTestId="filteringFormGroupCheckbox"
                textFieldProps={{ "data-testid": "scanGroupSelect" }}
                sx={{ flex: 1, minWidth: 280 }}
              />
            )}
          />
          {selectableFilters.length > 0 && (
            <Controller
              name="filterIDs"
              control={control}
              render={({ field }) => (
                <FilterSelect
                  filters={selectableFilters}
                  value={field.value}
                  onChange={field.onChange}
                  textFieldProps={{ "data-testid": "scanFilterSelect" }}
                  sx={{ flex: 1, minWidth: 250 }}
                />
              )}
            />
          )}
          <Button primary type="submit" endIcon={<SearchIcon />}>
            Search
          </Button>
        </Box>
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mt: 0.5 }}>
          <Button
            size="small"
            onClick={() => setMoreFiltersOpen(!moreFiltersOpen)}
            endIcon={moreFiltersOpen ? <ExpandLessIcon /> : <ExpandMoreIcon />}
            aria-expanded={moreFiltersOpen}
            data-testid="scanFiltersButton"
          >
            More filters{activeFilterCount > 0 && ` (${activeFilterCount})`}
          </Button>
          <CandidatesPreferences
            hasProfiles={scanningProfiles.length > 0}
            selectedScanningProfile={selectedScanningProfile}
            setSelectedScanningProfile={setSelectedScanningProfile}
          />
        </Box>
        <Collapse in={moreFiltersOpen} data-testid="scanFiltersPanel">
          <Box
            sx={{
              mt: 0.5,
              pt: 2,
              borderTop: 1,
              borderColor: "divider",
              display: "grid",
              gridTemplateColumns: {
                xs: "1fr",
                md: "1fr 1fr",
                lg: "1fr 1fr 1fr",
              },
              gap: 3,
            }}
          >
            <Box sx={column}>
              <Section title="Saved status">
                <FormTextField
                  select
                  name="savedStatus"
                  control={control}
                  data-testid="savedStatusSelect"
                  fullWidth
                >
                  {savedStatusOptions.map((option) => (
                    <MenuItem key={option.value} value={option.value}>
                      {option.label}
                    </MenuItem>
                  ))}
                </FormTextField>
                {showSavedGroups && (
                  <Controller
                    name="savedGroupIDs"
                    control={control}
                    render={({ field: { onChange, value } }) => (
                      <GroupSelect
                        groups={userAccessibleGroups}
                        value={value}
                        onChange={onChange}
                        label="Saved status groups"
                        checkboxTestId="savedStatusGroupCheckbox"
                        helperText="Defaults to the scanning groups"
                        textFieldProps={{
                          "data-testid": "savedStatusGroupSelect",
                        }}
                      />
                    )}
                  />
                )}
                <Controller
                  name="rejectedStatus"
                  control={control}
                  render={({ field: { onChange, value } }) => (
                    <SwitchField
                      label="Hide rejected candidates"
                      checked={value === "hide"}
                      onChange={(event) =>
                        onChange(event.target.checked ? "hide" : "show")
                      }
                      data-testid="rejectedStatusSelect"
                    />
                  )}
                />
              </Section>
              <Section title="Classifications">
                <Controller
                  name="classifications"
                  control={control}
                  render={({ field: { onChange, value } }) => (
                    <ClassificationSelect
                      selectedClassifications={value}
                      setSelectedClassifications={onChange}
                      showShortcuts
                    />
                  )}
                />
                {values.classifications?.length > 0 && (
                  <Controller
                    name="classificationsWith"
                    control={control}
                    render={({ field: { onChange, value } }) => (
                      <SwitchField
                        label={`${value ? "With" : "Without"} these classifications`}
                        checked={value}
                        onChange={(event) => onChange(event.target.checked)}
                      />
                    )}
                  />
                )}
              </Section>
              <Section title="Redshift">
                <Box sx={twoColumns}>
                  {[
                    ["redshiftMinimum", "minimum-redshift", "Minimum"],
                    ["redshiftMaximum", "maximum-redshift", "Maximum"],
                  ].map(([name, id, label]) => (
                    <FormTextField
                      key={name}
                      name={name as string}
                      control={control}
                      id={id}
                      label={label}
                      type="number"
                      slotProps={{
                        htmlInput: { step: 0.001 },
                        inputLabel: { shrink: true },
                      }}
                    />
                  ))}
                </Box>
              </Section>
            </Box>
            <Box sx={column}>
              <Section title="GCN event">
                {favoriteLocalizations.length > 0 && (
                  <SearchableSelect
                    id="favorite-localizations"
                    label="Favorite skymap"
                    options={favoriteLocalizations}
                    getOptionLabel={(option: FavoriteLocalization) =>
                      `${option.dateobs} · ${option.localization_name}`
                    }
                    value={
                      (gcnEvent &&
                        favoriteLocalizations.find(
                          (f) => f.id === values.localizationid,
                        )) ||
                      null
                    }
                    isOptionEqualToValue={(o: any, v: any) => o.id === v.id}
                    onChange={(_event, favorite: any) =>
                      favorite
                        ? selectFavoriteLocalization(favorite)
                        : selectGcnEvent(null)
                    }
                    renderOption={(
                      { key, ...props }: any,
                      option: FavoriteLocalization,
                    ) => (
                      <Box component="li" key={key} {...props} sx={{ gap: 1 }}>
                        <Box
                          component="span"
                          sx={{
                            display: "flex",
                            alignItems: "center",
                            gap: 1,
                            minWidth: 0,
                            wordBreak: "break-all",
                          }}
                        >
                          <StarIcon fontSize="small" color="warning" />
                          <span>
                            {option.dateobs}
                            <Box
                              component="span"
                              sx={{
                                display: "block",
                                typography: "caption",
                                color: "text.secondary",
                              }}
                            >
                              {option.localization_name}
                            </Box>
                          </span>
                        </Box>
                        <Tooltip title="Remove from favorites">
                          <IconButton
                            size="small"
                            sx={{ ml: "auto" }}
                            aria-label="Remove from favorites"
                            onClick={(event) => {
                              event.stopPropagation();
                              removeFavorite(option.id);
                            }}
                          >
                            <CloseIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      </Box>
                    )}
                  />
                )}
                <SearchableSelect
                  id="gcn-event-filtering"
                  label="Dateobs/Name"
                  options={gcnEventOptions}
                  getOptionLabel={(option: any) =>
                    `${option?.dateobs}${option?.aliases?.length > 0 ? ` (${option.aliases})` : ""}`
                  }
                  onInputChange={(event, value) => {
                    const typed =
                      ["change", "clear"].includes(event?.type) && value;
                    const cleared = event?.type === "click" && value === "";
                    if (typed || cleared)
                      setGcnEventsParams({ partialdateobs: value });
                  }}
                  value={gcnEvent}
                  isOptionEqualToValue={(o: any, v: any) => o.id === v.id}
                  onChange={(_event, newValue: any) => selectGcnEvent(newValue)}
                />
                {gcnEvent && (
                  <>
                    <Typography variant="caption" color="text.secondary">
                      Keeps every candidate inside the localization,
                      crossmatched or not.
                    </Typography>
                    <Box sx={twoColumns}>
                      <FormTextField
                        select
                        name="localizationid"
                        control={control}
                        label="Localization"
                      >
                        {gcnEvent.localizations?.map((localization: any) => (
                          <MenuItem
                            value={localization.id}
                            key={localization.id}
                          >
                            {localization.localization_name}
                          </MenuItem>
                        ))}
                      </FormTextField>
                      <FormTextField
                        name="localizationCumprob"
                        control={control}
                        id="cumprob"
                        label="Cumulative Probability"
                        type="number"
                        slotProps={{
                          htmlInput: { step: 0.01, min: 0, max: 1 },
                        }}
                      />
                      <FormTextField
                        name="firstDetectionAfter"
                        control={control}
                        label="First Detection After (UTC)"
                        slotProps={{ inputLabel: { shrink: true } }}
                      />
                      <FormTextField
                        name="lastDetectionBefore"
                        control={control}
                        label="Last Detection Before (UTC)"
                        slotProps={{ inputLabel: { shrink: true } }}
                      />
                      <FormTextField
                        name="numberDetections"
                        control={control}
                        id="minNbDect"
                        label="Minimum Number of Detections"
                        type="number"
                        slotProps={{ htmlInput: { step: 1, min: 1 } }}
                      />
                    </Box>
                    <Box>
                      <FormCheckbox
                        name="requireDetections"
                        control={control}
                        label="Require detections"
                        tooltip="If unchecked, ignore all constraints on detections."
                      />
                      <FormCheckbox
                        name="excludeForcedPhotometry"
                        control={control}
                        label="Ignore Forced Photometry"
                        tooltip="If checked, do not account for forced photometry when applying detections constraints"
                      />
                    </Box>
                  </>
                )}
              </Section>
              {showCrossmatchCuts && (
                <Section title="GCN crossmatch cuts">
                  <Box sx={twoColumns}>
                    {gcnNumberFields.map(({ name, label, ...htmlInput }) => (
                      <FormTextField
                        key={name}
                        name={name}
                        control={control}
                        id={name}
                        label={label}
                        type="number"
                        slotProps={{ htmlInput }}
                      />
                    ))}
                  </Box>
                </Section>
              )}
            </Box>
            <Box sx={column}>
              <Section
                title="Annotation filtering"
                error={
                  Boolean(errors["filterOrigin"]) &&
                  "Choose an origin and key, then either a value or both bounds"
                }
              >
                <Box sx={twoColumns}>
                  <Controller
                    name="filterOrigin"
                    control={control}
                    rules={{ validate: validateAnnotationFilter }}
                    render={({ field: { value } }) => (
                      <SearchableSelect
                        id="annotationFilteringOriginSelect"
                        label="Origin"
                        data-testid="annotationFilteringOriginSelect"
                        options={annotationOrigins}
                        filterOptions={(options, state) =>
                          filterAnnotationOrigins(options, state.inputValue)
                        }
                        value={value}
                        onChange={(_event, origin) =>
                          origin
                            ? resetFields({
                                filterOrigin: origin,
                                ...(origin !== value && { filterKey: null }),
                              })
                            : resetFields({
                                filterOrigin: null,
                                filterKey: null,
                                filterValue: "",
                                filterMin: "",
                                filterMax: "",
                              })
                        }
                      />
                    )}
                  />
                  <Controller
                    name="filterKey"
                    control={control}
                    render={({ field: { onChange, value } }) => (
                      <SearchableSelect
                        id="annotationFilteringKeySelect"
                        label="Key"
                        data-testid="annotationFilteringKeySelect"
                        options={annotationKeys(
                          availableAnnotationsInfo,
                          values.filterOrigin,
                        )}
                        value={value}
                        onChange={(_event, key) => onChange(key)}
                      />
                    )}
                  />
                </Box>
                <Tooltip title="Exact match. Use true or false for a boolean; leave blank to filter on a numeric range instead.">
                  <Box>
                    <FormTextField
                      name="filterValue"
                      control={control}
                      id="annotationFilteringValue"
                      label="Value"
                      fullWidth
                    />
                  </Box>
                </Tooltip>
                <Box sx={twoColumns}>
                  <FormTextField
                    name="filterMin"
                    control={control}
                    id="annotationFilteringMin"
                    label="Min"
                    type="number"
                  />
                  <FormTextField
                    name="filterMax"
                    control={control}
                    id="annotationFilteringMax"
                    label="Max"
                    type="number"
                  />
                </Box>
              </Section>
              <Section
                title="Annotation sorting"
                error={
                  Boolean(errors["sortingOrigin"]) &&
                  "All sorting fields must be left empty or all filled out"
                }
              >
                <Box sx={twoColumns}>
                  <Controller
                    name="sortingOrigin"
                    control={control}
                    rules={{ validate: validateSorting }}
                    render={({ field: { value } }) => (
                      <SearchableSelect
                        id="annotationSortingOriginSelect"
                        label="Origin"
                        data-testid="annotationSortingOriginSelect"
                        options={annotationOrigins}
                        filterOptions={(options, state) =>
                          filterAnnotationOrigins(options, state.inputValue)
                        }
                        value={value}
                        onChange={(_event, origin) =>
                          origin
                            ? resetFields({
                                sortingOrigin: origin,
                                ...(origin !== value && { sortingKey: null }),
                              })
                            : resetFields({
                                sortingOrigin: null,
                                sortingKey: null,
                                sortingOrder: null,
                              })
                        }
                      />
                    )}
                  />
                  <Controller
                    name="sortingKey"
                    control={control}
                    rules={{ validate: validateSorting }}
                    render={({ field: { onChange, value } }) => (
                      <SearchableSelect
                        id="annotationSortingKeySelect"
                        label="Key"
                        data-testid="annotationSortingKeySelect"
                        options={annotationKeys(
                          availableAnnotationsInfo,
                          values.sortingOrigin,
                        )}
                        value={value}
                        onChange={(_event, key) => {
                          if (key === null)
                            resetFields({
                              sortingKey: null,
                              sortingOrder: null,
                            });
                          else if (getValues("sortingOrder") === null)
                            resetFields({
                              sortingKey: key,
                              sortingOrder: "asc",
                            });
                          else onChange(key);
                        }}
                      />
                    )}
                  />
                  <Controller
                    name="sortingOrder"
                    control={control}
                    render={({ field: { onChange, value } }) => (
                      <SearchableSelect
                        id="annotationSortingOrderSelect"
                        label="Order"
                        data-testid="annotationSortingOrderSelect"
                        options={["asc", "desc"]}
                        value={value}
                        getOptionLabel={(option) =>
                          sortingOrderLabels[option] ?? "None"
                        }
                        onChange={(_event, order) => onChange(order)}
                      />
                    )}
                  />
                </Box>
              </Section>
            </Box>
          </Box>
          <Box sx={{ display: "flex", justifyContent: "flex-end", mt: 1 }}>
            <Tooltip title="Reset all filters and search parameters to default (or selected profile)">
              <Button
                onClick={() => {
                  setInitialPageNumber(1);
                  resetForm();
                }}
                endIcon={<RestartAltIcon />}
              >
                Reset
              </Button>
            </Tooltip>
          </Box>
        </Collapse>
      </Paper>
      {(errors["startDate"] || errors["endDate"]) && (
        <FormValidationError message="Invalid date range." />
      )}
    </>
  );
};

export default FilterCandidateList;
