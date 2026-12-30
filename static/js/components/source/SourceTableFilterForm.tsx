import { useEffect, useRef, useState } from "react";
import Paper from "@mui/material/Paper";
import ButtonGroup from "@mui/material/ButtonGroup";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import TextField from "@mui/material/TextField";
import { makeStyles } from "tss-react/mui";
import Typography from "@mui/material/Typography";
import Select from "@mui/material/Select";
import MenuItem from "@mui/material/MenuItem";
import { Controller, useForm, useWatch } from "react-hook-form";

import { showNotification } from "baselayer/components/Notifications";
import Button from "../Button";

import { allowedClasses } from "../classification/ClassificationForm";

import { useAppDispatch } from "../../types/hooks";
import { useGetGcnEventsQuery } from "../../ducks/gcnEvents";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import { useGetConfigQuery } from "../../ducks/config";
import {
  useGetSpatialCatalogsQuery,
  useGetSpatialCatalogQuery,
} from "../../ducks/spatialCatalogs";
import SearchableValueSelect from "../SearchableValueSelect";

const useStyles = makeStyles()((theme) => ({
  paperDiv: {
    padding: "1rem",
    height: "100%",
  },
  tableGrid: {
    width: "100%",
  },
  formControl: {
    margin: theme.spacing(1),
    minWidth: 120,
  },
  paper: {
    padding: "1rem",
    marginTop: "1rem",
    maxHeight: "calc(100vh - 5rem)",
    overflow: "scroll",
  },
  root: {
    display: "flex",
    flexWrap: "wrap",
    justifyContent: "space-between",
    "& .MuiTextField-root": {
      margin: theme.spacing(0.2),
      width: "10rem",
    },
  },
  formItem: {
    flex: "1 1 45%",
    margin: "0.5rem",
  },
  formItemRightColumn: {
    flex: "1 1 50%",
    margin: "0.5rem",
  },
  positionField: {
    width: "33%",
    "& > label": {
      fontSize: "0.875rem",
      [theme.breakpoints.up("sm")]: {
        fontSize: "1rem",
      },
    },
  },
  formButtons: {
    width: "100%",
    margin: "0.5rem",
  },
  title: {
    margin: "0.5rem 0rem 0rem 0rem",
  },
  multiSelect: {
    maxWidth: "100%",
    "& > div": {
      whiteSpace: "normal",
    },
  },
  checkboxGroup: {
    display: "flex",
    flexWrap: "wrap",
    width: "100%",
    "& > label": {
      marginRight: "1rem",
    },
  },
  select: {
    width: "40%",
    height: "3rem",
  },
  selectItems: {
    display: "flex",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "left",
    gap: "0.25rem",
  },
  selectItem: {
    whiteSpace: "break-spaces",
  },
}));

const EMPTY_FILTER_VALUES = {
  sourceID: "",
  position: { ra: "", dec: "", radius: "" },
  savedAfter: "",
  savedBefore: "",
  startDate: "",
  endDate: "",
  simbadClass: "",
  classifications: [] as string[],
  classifications_simul: false,
  nonclassifications: [] as string[],
  unclassified: false,
  minRedshift: "",
  maxRedshift: "",
  minPeakMagnitude: "",
  maxPeakMagnitude: "",
  alias: "",
  origin: "",
  commentsFilter: "",
  annotationsFilter: "",
  commentsFilterAuthor: "",
  annotationsFilterOrigin: "",
  commentsFilterAfter: "",
  commentsFilterBefore: "",
  annotationsFilterAfter: "",
  annotationsFilterBefore: "",
  minLatestMagnitude: "",
  maxLatestMagnitude: "",
  hasTNSname: false,
  hasSpectrum: false,
  hasFollowupRequest: false,
  hasBeenLabelled: false,
  hasNotBeenLabelled: false,
  currentUserLabeller: false,
  hasSpectrumAfter: "",
  hasSpectrumBefore: "",
  followupRequestStatus: "",
  gcneventid: "" as string | number,
  localizationid: "" as string | number,
  spatialcatalogid: "" as string | number,
  spatialcatalogentryid: "" as string | number,
};

const toStringValue = (v: any): string =>
  v === undefined || v === null ? "" : String(v);

const toStringArray = (v: any): string[] => {
  if (Array.isArray(v)) return v.map(String);
  if (typeof v === "string" && v.length > 0) return [v];
  return [];
};

const normalizeSelectionId = (raw: any) =>
  raw === -1 || raw === "-1" || raw === "" || raw == null ? "" : raw;

const buildInitialFormValues = (initialValues?: Record<string, any> | null) => {
  if (!initialValues) return EMPTY_FILTER_VALUES;
  return {
    ...EMPTY_FILTER_VALUES,
    sourceID: toStringValue(initialValues["sourceID"]),
    position: {
      ra: toStringValue(initialValues["position"]?.ra ?? initialValues["ra"]),
      dec: toStringValue(
        initialValues["position"]?.dec ?? initialValues["dec"],
      ),
      radius: toStringValue(
        initialValues["position"]?.radius ?? initialValues["radius"],
      ),
    },
    savedAfter: toStringValue(initialValues["savedAfter"]),
    savedBefore: toStringValue(initialValues["savedBefore"]),
    startDate: toStringValue(initialValues["startDate"]),
    endDate: toStringValue(initialValues["endDate"]),
    simbadClass: toStringValue(initialValues["simbadClass"]),
    classifications: toStringArray(initialValues["classifications"]),
    classifications_simul: Boolean(initialValues["classifications_simul"]),
    nonclassifications: toStringArray(initialValues["nonclassifications"]),
    unclassified: Boolean(initialValues["unclassified"]),
    minRedshift: toStringValue(initialValues["minRedshift"]),
    maxRedshift: toStringValue(initialValues["maxRedshift"]),
    minPeakMagnitude: toStringValue(initialValues["minPeakMagnitude"]),
    maxPeakMagnitude: toStringValue(initialValues["maxPeakMagnitude"]),
    alias: toStringValue(initialValues["alias"]),
    origin: toStringValue(initialValues["origin"]),
    commentsFilter: toStringValue(initialValues["commentsFilter"]),
    annotationsFilter: toStringValue(initialValues["annotationsFilter"]),
    commentsFilterAuthor: toStringValue(initialValues["commentsFilterAuthor"]),
    annotationsFilterOrigin: toStringValue(
      initialValues["annotationsFilterOrigin"],
    ),
    commentsFilterAfter: toStringValue(initialValues["commentsFilterAfter"]),
    commentsFilterBefore: toStringValue(initialValues["commentsFilterBefore"]),
    annotationsFilterAfter: toStringValue(
      initialValues["annotationsFilterAfter"],
    ),
    annotationsFilterBefore: toStringValue(
      initialValues["annotationsFilterBefore"],
    ),
    minLatestMagnitude: toStringValue(initialValues["minLatestMagnitude"]),
    maxLatestMagnitude: toStringValue(initialValues["maxLatestMagnitude"]),
    hasTNSname: Boolean(initialValues["hasTNSname"]),
    hasSpectrum: Boolean(initialValues["hasSpectrum"]),
    hasFollowupRequest: Boolean(initialValues["hasFollowupRequest"]),
    hasBeenLabelled: Boolean(initialValues["hasBeenLabelled"]),
    hasNotBeenLabelled: Boolean(initialValues["hasNotBeenLabelled"]),
    currentUserLabeller: Boolean(initialValues["currentUserLabeller"]),
    hasSpectrumAfter: toStringValue(initialValues["hasSpectrumAfter"]),
    hasSpectrumBefore: toStringValue(initialValues["hasSpectrumBefore"]),
    followupRequestStatus: toStringValue(
      initialValues["followupRequestStatus"],
    ),
  };
};

interface SourceTableFilterFormProps {
  handleFilterSubmit: (...args: any[]) => void;
  spatialCatalogQuery?: boolean;
  initialValues?: Record<string, any> | null | undefined;
}

const SourceTableFilterForm = ({
  handleFilterSubmit,
  spatialCatalogQuery = true,
  initialValues = null,
}: SourceTableFilterFormProps) => {
  const { classes }: { classes: any } = useStyles();
  const dispatch = useAppDispatch();

  // Get unique classification names, in alphabetical order
  const { data: taxonomyList } = useGetTaxonomiesQuery();
  const latestTaxonomyList = taxonomyList?.filter((t: any) => t.isLatest);
  let classifications: any[] = [];
  latestTaxonomyList?.forEach((taxonomy: any) => {
    const currentClasses = allowedClasses(taxonomy.hierarchy).map(
      (option: any) => `${taxonomy.name}: ${option.class}`,
    );
    classifications = classifications.concat(currentClasses);
  });
  classifications = Array.from(new Set(classifications)).sort();

  const maxNumDaysUsingLocalization = useGetConfigQuery().data?.[
    "maxNumDaysUsingLocalization"
  ] as number | undefined;
  const { data: gcnEvents } = useGetGcnEventsQuery() as { data: any };
  const [selectedGcnEventId, setSelectedGcnEventId] = useState<any>(null);

  const { data: spatialCatalogs } = useGetSpatialCatalogsQuery();
  const [selectedSpatialCatalogId, setSelectedSpatialCatalogId] =
    useState<any>(null);
  const { data: spatialCatalog } = useGetSpatialCatalogQuery(
    selectedSpatialCatalogId,
    {
      skip: !selectedSpatialCatalogId || Number(selectedSpatialCatalogId) <= 0,
    },
  );

  const { handleSubmit, control, reset, getValues, setValue } = useForm({
    defaultValues: buildInitialFormValues(initialValues),
  });

  const [hasBeenLabelled, hasNotBeenLabelled] = useWatch({
    control,
    name: ["hasBeenLabelled", "hasNotBeenLabelled"],
  });
  const canFilterByMe = Boolean(hasBeenLabelled || hasNotBeenLabelled);

  const syncedInitialGcnRef = useRef(false);
  const syncedInitialCatalogRef = useRef(false);
  const syncedInitialEntryRef = useRef(false);

  useEffect(() => {
    if (
      syncedInitialGcnRef.current ||
      !initialValues?.["localizationDateobs"] ||
      !gcnEvents?.events?.length
    ) {
      return;
    }
    syncedInitialGcnRef.current = true;
    const matchedEvent = gcnEvents.events.find(
      (ev: any) => ev.dateobs === initialValues["localizationDateobs"],
    );
    if (!matchedEvent) return;
    setSelectedGcnEventId(matchedEvent.id);
    setValue("gcneventid", matchedEvent.id);
    if (initialValues["localizationName"]) {
      const matchedLoc = matchedEvent.localizations?.find(
        (loc: any) =>
          loc.localization_name === initialValues["localizationName"],
      );
      if (matchedLoc) {
        setValue("localizationid", matchedLoc.id);
      }
    }
  }, [gcnEvents, initialValues, setValue]);

  useEffect(() => {
    if (
      syncedInitialCatalogRef.current ||
      !initialValues?.["spatialCatalogName"] ||
      !spatialCatalogs?.length
    ) {
      return;
    }
    syncedInitialCatalogRef.current = true;
    const matchedCatalog = spatialCatalogs.find(
      (cat: any) => cat.catalog_name === initialValues["spatialCatalogName"],
    );
    if (matchedCatalog?.id == null) return;
    setSelectedSpatialCatalogId(matchedCatalog.id);
    setValue("spatialcatalogid", matchedCatalog.id);
  }, [spatialCatalogs, initialValues, setValue]);

  useEffect(() => {
    if (
      syncedInitialEntryRef.current ||
      !initialValues?.["spatialCatalogEntryName"] ||
      !spatialCatalog?.entries?.length
    ) {
      return;
    }
    syncedInitialEntryRef.current = true;
    const matchedEntry = spatialCatalog.entries.find(
      (entry: any) =>
        entry.entry_name === initialValues["spatialCatalogEntryName"],
    );
    if (matchedEntry?.id != null) {
      setValue("spatialcatalogentryid", matchedEntry.id);
    }
  }, [spatialCatalog, initialValues, setValue]);

  const handleClickReset = () => {
    syncedInitialGcnRef.current = true;
    syncedInitialCatalogRef.current = true;
    syncedInitialEntryRef.current = true;
    setSelectedGcnEventId(null);
    setSelectedSpatialCatalogId(null);
    reset(EMPTY_FILTER_VALUES);
  };

  const gcnEventsLookUp: Record<string, any> = {};

  gcnEvents?.events.forEach((gcnEvent: any) => {
    gcnEventsLookUp[gcnEvent.id] = gcnEvent;
  });

  const gcnEventsSelect = gcnEvents
    ? [
        {
          id: -1,
          dateobs: "Clear Selection",
        },
        ...gcnEvents.events,
      ]
    : [];

  const spatialCatalogsLookUp: Record<string, any> = {};

  spatialCatalogs?.forEach((catalog: any) => {
    spatialCatalogsLookUp[catalog.id] = catalog;
  });

  const spatialCatalogsSelect = spatialCatalogs
    ? [
        {
          id: -1,
          catalog_name: "Clear Selection",
        },
        ...spatialCatalogs,
      ]
    : [];

  const validate = (formData: any) => {
    let valid = true;
    const gcnEventId = normalizeSelectionId(formData.gcneventid);
    const localizationId = normalizeSelectionId(formData.localizationid);
    if (
      formData.currentUserLabeller === true &&
      formData.hasBeenLabelled === false &&
      formData.hasNotBeenLabelled === false
    ) {
      dispatch(
        showNotification(
          "Please specify whether to filter for labelled or not labelled sources by the current user",
          "error",
        ),
      );
      valid = false;
    }
    if (gcnEventId !== "" || localizationId !== "") {
      if (formData.startDate === "" || formData.endDate === "") {
        dispatch(
          showNotification(
            "Please enter First and Last Detected dates when filtering by GCN Event",
            "error",
          ),
        );
        valid = false;
      } else if (new Date(formData.startDate) > new Date(formData.endDate)) {
        dispatch(
          showNotification(
            "First Detected date must be before Last Detected date",
            "error",
          ),
        );
        valid = false;
      } // check if there are more than maxNumDaysUsingLocalization days between start and end date
      else if (
        (new Date(formData.endDate).getTime() -
          new Date(formData.startDate).getTime()) /
          (1000 * 60 * 60 * 24) >
        (maxNumDaysUsingLocalization || 31)
      ) {
        dispatch(
          showNotification(
            `Please enter a date range less than ${
              maxNumDaysUsingLocalization || 31
            } days`,
            "error",
          ),
        );
        valid = false;
      }
    }
    return valid;
  };

  const handleFilterPreSubmit = (rawFormData: any) => {
    const formData: any = {
      ...rawFormData,
      gcneventid: normalizeSelectionId(rawFormData.gcneventid),
      localizationid: normalizeSelectionId(rawFormData.localizationid),
      spatialcatalogid: normalizeSelectionId(rawFormData.spatialcatalogid),
      spatialcatalogentryid: normalizeSelectionId(
        rawFormData.spatialcatalogentryid,
      ),
    };
    if (validate(formData)) {
      if (formData.gcneventid !== "") {
        formData.localizationDateobs =
          gcnEventsLookUp[formData.gcneventid]?.dateobs;
        if (formData.localizationid !== "") {
          formData.localizationName = gcnEventsLookUp[
            formData.gcneventid
          ]?.localizations?.filter(
            (l: any) => l.id === formData.localizationid,
          )[0]?.localization_name;
          formData.localizationid = "";
        }
        formData.gcneventid = "";
      }
      if (formData.spatialcatalogid !== "") {
        formData.spatialCatalogName =
          spatialCatalogsLookUp[formData.spatialcatalogid]?.catalog_name;
        if (formData.spatialcatalogentryid !== "") {
          formData.spatialCatalogEntryName = spatialCatalog?.entries?.filter(
            (l: any) => l.id === formData.spatialcatalogentryid,
          )[0]?.entry_name;
          formData.spatialcatalogentryid = "";
        }
        formData.spatialcatalogid = "";
      }
      handleFilterSubmit(formData);
    }
  };

  return (
    <Paper className={classes.paper} variant="outlined">
      <div>
        <h4> Filter Sources By</h4>
      </div>
      <form
        className={classes.root}
        onSubmit={handleSubmit(handleFilterPreSubmit)}
      >
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Name/ID/TNS
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                label="Source ID/Name"
                name="sourceID"
                onChange={onChange}
                value={value}
              />
            )}
            name="sourceID"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Position
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="RA (deg)"
                name="position.ra"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                className={classes.positionField}
                onChange={onChange}
                value={value}
              />
            )}
            name="position.ra"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Dec (deg)"
                name="position.dec"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                className={classes.positionField}
                onChange={onChange}
                value={value}
              />
            )}
            name="position.dec"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Radius (deg)"
                name="position.radius"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                className={classes.positionField}
                onChange={onChange}
                value={value}
              />
            )}
            name="position.radius"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Time Saved (UTC)
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Saved After"
                name="savedAfter"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="savedAfter"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Saved Before"
                name="savedBefore"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="savedBefore"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Time First/Last Detected (UTC)
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="First Detected After"
                name="startDate"
                placeholder="2012-08-30T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="startDate"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Last Detected Before"
                name="endDate"
                placeholder="2012-08-30T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="endDate"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Simbad Class
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Class Name"
                type="text"
                name="simbadClass"
                onChange={onChange}
                value={value}
              />
            )}
            name="simbadClass"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Classification
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <SearchableValueSelect
                id="classifications-select"
                textFieldProps={
                  { "data-testid": "classifications-select" } as any
                }
                multiple
                options={classifications}
                value={value}
                onChange={onChange}
                className={classes.multiSelect}
                sx={{ "& .MuiTextField-root": { width: "100%" } }}
                fullWidth
              />
            )}
            name="classifications"
            control={control}
          />
          <Typography variant="subtitle2" className={classes.title}>
            Require all classifications?
          </Typography>
          <FormControlLabel
            label=""
            control={
              <Controller
                render={({ field: { onChange, value } }) => (
                  <Checkbox
                    color="primary"
                    {...({ type: "checkbox" } as any)}
                    onChange={(event) => onChange(event.target.checked)}
                    checked={value}
                  />
                )}
                name="classifications_simul"
                control={control}
              />
            }
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Non-Classifications
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <SearchableValueSelect
                id="nonclassifications-select"
                textFieldProps={
                  { "data-testid": "nonclassifications-select" } as any
                }
                multiple
                options={classifications}
                value={value}
                onChange={onChange}
                className={classes.multiSelect}
                sx={{ "& .MuiTextField-root": { width: "100%" } }}
                fullWidth
              />
            )}
            name="nonclassifications"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Only unclassified (by humans)
          </Typography>
          <FormControlLabel
            label=""
            control={
              <Controller
                render={({ field: { onChange, value } }) => (
                  <Checkbox
                    color="primary"
                    {...({ type: "checkbox" } as any)}
                    onChange={(event) => onChange(event.target.checked)}
                    checked={value}
                  />
                )}
                name="unclassified"
                control={control}
              />
            }
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Redshift
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Min"
                name="minRedshift"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                onChange={onChange}
                value={value}
              />
            )}
            name="minRedshift"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Max"
                name="maxRedshift"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                onChange={onChange}
                value={value}
              />
            )}
            name="maxRedshift"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Peak Magnitude
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Min"
                name="minPeakMagnitude"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                onChange={onChange}
                value={value}
              />
            )}
            name="minPeakMagnitude"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Max"
                name="maxPeakMagnitude"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                onChange={onChange}
                value={value}
              />
            )}
            name="maxPeakMagnitude"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Alias
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Alias"
                type="text"
                name="alias"
                data-testid="alias-text"
                onChange={onChange}
                value={value}
              />
            )}
            name="alias"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Origin
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Origin"
                type="text"
                name="origin"
                data-testid="origin-text"
                onChange={onChange}
                value={value}
              />
            )}
            name="origin"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Comment
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Comment"
                type="text"
                name="commentsFilter"
                data-testid="comment-text"
                onChange={onChange}
                value={value}
              />
            )}
            name="commentsFilter"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Annotation
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Annotation"
                type="text"
                name="annotationsFilter"
                data-testid="annotation-text"
                onChange={onChange}
                value={value}
              />
            )}
            name="annotationsFilter"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Comment Author
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Comment Author"
                type="text"
                name="commentsFilterAuthor"
                data-testid="comment-author-text"
                onChange={onChange}
                value={value}
              />
            )}
            name="commentsFilterAuthor"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Annotation Origin
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Annotation Origin"
                type="text"
                name="annotationsFilterOrigin"
                data-testid="annotation-origin-text"
                onChange={onChange}
                value={value}
              />
            )}
            name="annotationsFilterOrigin"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Comment Created (UTC)
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Comment After"
                name="commentsFilterAfter"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="commentsFilterAfter"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Comment Before"
                name="commentsFilterBefore"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="commentsFilterBefore"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Annotation Created (UTC)
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Annotation After"
                name="annotationsFilterAfter"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="annotationsFilterAfter"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Annotation Before"
                name="annotationsFilterBefore"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="annotationsFilterBefore"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Latest Magnitude
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Min"
                name="minLatestMagnitude"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                onChange={onChange}
                value={value}
              />
            )}
            name="minLatestMagnitude"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Max"
                name="maxLatestMagnitude"
                type="number"
                slotProps={{
                  htmlInput: {
                    step: 0.001,
                  },
                }}
                onChange={onChange}
                value={value}
              />
            )}
            name="maxLatestMagnitude"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Which have a...
          </Typography>
          <div className={classes.checkboxGroup}>
            <FormControlLabel
              label="TNS Name"
              labelPlacement="start"
              control={
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <Checkbox
                      color="primary"
                      {...({ type: "checkbox" } as any)}
                      onChange={(event) => onChange(event.target.checked)}
                      checked={value}
                    />
                  )}
                  name="hasTNSname"
                  control={control}
                />
              }
            />
            <FormControlLabel
              label="Spectrum"
              labelPlacement="start"
              control={
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <Checkbox
                      color="primary"
                      {...({ type: "checkbox" } as any)}
                      onChange={(event) => onChange(event.target.checked)}
                      checked={value}
                    />
                  )}
                  name="hasSpectrum"
                  control={control}
                />
              }
            />
            <FormControlLabel
              label="FollowupRequest"
              labelPlacement="start"
              control={
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <Checkbox
                      color="primary"
                      {...({ type: "checkbox" } as any)}
                      onChange={(event) => onChange(event.target.checked)}
                      checked={value}
                    />
                  )}
                  name="hasFollowupRequest"
                  control={control}
                />
              }
            />
          </div>
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            Which have been...
          </Typography>
          <div className={classes.checkboxGroup}>
            <FormControlLabel
              label="labelled"
              labelPlacement="start"
              control={
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <Checkbox
                      color="primary"
                      {...({ type: "checkbox" } as any)}
                      onChange={(event) => {
                        const checked = event.target.checked;
                        onChange(checked);
                        if (!checked && !getValues("hasNotBeenLabelled")) {
                          setValue("currentUserLabeller", false);
                        }
                      }}
                      checked={value}
                    />
                  )}
                  name="hasBeenLabelled"
                  control={control}
                />
              }
            />
            <FormControlLabel
              label="not labelled"
              labelPlacement="start"
              control={
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <Checkbox
                      color="primary"
                      {...({ type: "checkbox" } as any)}
                      onChange={(event) => {
                        const checked = event.target.checked;
                        onChange(checked);
                        if (!checked && !getValues("hasBeenLabelled")) {
                          setValue("currentUserLabeller", false);
                        }
                      }}
                      checked={value}
                    />
                  )}
                  name="hasNotBeenLabelled"
                  control={control}
                />
              }
            />
            <FormControlLabel
              label="by me"
              labelPlacement="start"
              disabled={!canFilterByMe}
              control={
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <Checkbox
                      color="primary"
                      {...({ type: "checkbox" } as any)}
                      onChange={(event) => onChange(event.target.checked)}
                      checked={value}
                      disabled={!canFilterByMe}
                    />
                  )}
                  name="currentUserLabeller"
                  control={control}
                />
              }
            />
          </div>
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Time of Most Recent Spectrum (UTC)
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Spectrum After"
                name="hasSpectrumAfter"
                data-testid="hasSpectrumAfterTest"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="hasSpectrumAfter"
            control={control}
          />
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Spectrum Before"
                name="hasSpectrumBefore"
                data-testid="hasSpectrumBeforeTest"
                placeholder="2021-01-01T00:00:00"
                onChange={onChange}
                value={value}
              />
            )}
            name="hasSpectrumBefore"
            control={control}
          />
        </div>
        <div className={classes.formItem}>
          <Typography variant="subtitle2" className={classes.title}>
            Followup Request Status
          </Typography>
          <Controller
            render={({ field: { onChange, value } }) => (
              <TextField
                size="small"
                label="Followup Request Status"
                name="followupRequestStatus"
                data-testid="hasFollowupRequestStatusTest"
                onChange={onChange}
                value={value}
              />
            )}
            name="followupRequestStatus"
            control={control}
          />
        </div>
        <div className={classes.formItemRightColumn}>
          <Typography variant="subtitle2" className={classes.title}>
            GCN Event
          </Typography>
          <div className={classes.selectItems}>
            <Controller
              render={({ field: { value } }) => (
                <Select
                  inputProps={{ MenuProps: { disableScrollLock: true } }}
                  labelId="gcnEventSelectLabel"
                  value={value || ""}
                  onChange={(event) => {
                    syncedInitialGcnRef.current = true;
                    const nextGcnEventId = normalizeSelectionId(
                      event.target.value,
                    );
                    reset({
                      ...getValues(),
                      gcneventid: nextGcnEventId,
                      localizationid:
                        nextGcnEventId === ""
                          ? ""
                          : gcnEventsLookUp[nextGcnEventId as any]
                              ?.localizations?.[0]?.id || "",
                    });
                    setSelectedGcnEventId(nextGcnEventId || null);
                  }}
                  className={classes.select}
                >
                  {gcnEventsSelect?.map((gcnEvent: any) => (
                    <MenuItem
                      value={gcnEvent.id}
                      key={gcnEvent.id}
                      className={classes.selectItem}
                    >
                      {`${gcnEvent.dateobs}`}
                    </MenuItem>
                  ))}
                </Select>
              )}
              name="gcneventid"
              control={control}
            />
            <Controller
              render={({ field: { onChange, value } }) => (
                <Select
                  inputProps={{ MenuProps: { disableScrollLock: true } }}
                  labelId="localizationSelectLabel"
                  value={value || ""}
                  onChange={(event) => {
                    onChange(normalizeSelectionId(event.target.value));
                  }}
                  className={classes.select}
                  disabled={!selectedGcnEventId}
                >
                  {gcnEventsLookUp[selectedGcnEventId]?.localizations?.map(
                    (localization: any) => (
                      <MenuItem
                        value={localization.id}
                        key={localization.id}
                        className={classes.selectItem}
                      >
                        {`${localization.localization_name}`}
                      </MenuItem>
                    ),
                  )}
                </Select>
              )}
              name="localizationid"
              control={control}
            />
          </div>
        </div>
        <div>
          {spatialCatalogQuery && (
            <div className={classes.formItemRightColumn}>
              <Typography variant="subtitle2" className={classes.title}>
                Spatial Catalog
              </Typography>
              <div className={classes.selectItems}>
                <Controller
                  render={({ field: { value } }) => (
                    <SearchableValueSelect
                      options={spatialCatalogsSelect ?? []}
                      getOptionLabel={(cat) => `${cat.catalog_name}`}
                      value={value || null}
                      onChange={(catalogId) => {
                        syncedInitialCatalogRef.current = true;
                        syncedInitialEntryRef.current = true;
                        const nextCatalogId = normalizeSelectionId(catalogId);
                        reset({
                          ...getValues(),
                          spatialcatalogid: nextCatalogId,
                          spatialcatalogentryid: "",
                        });
                        setSelectedSpatialCatalogId(nextCatalogId || null);
                      }}
                      className={classes.select}
                    />
                  )}
                  name="spatialcatalogid"
                  control={control}
                />
                <Controller
                  render={({ field: { onChange, value } }) => (
                    <SearchableValueSelect
                      options={spatialCatalog?.entries ?? []}
                      getOptionLabel={(entry) => `${entry.entry_name}`}
                      value={value || null}
                      onChange={(entryId) =>
                        onChange(normalizeSelectionId(entryId))
                      }
                      className={classes.select}
                      disabled={!selectedSpatialCatalogId}
                    />
                  )}
                  name="spatialcatalogentryid"
                  control={control}
                />
              </div>
            </div>
          )}
        </div>
        <div className={classes.formButtons}>
          <ButtonGroup aria-label="contained primary button group">
            <Button primary type="submit">
              Submit
            </Button>
            <Button primary onClick={handleClickReset}>
              Reset
            </Button>
          </ButtonGroup>
        </div>
      </form>
    </Paper>
  );
};

export default SourceTableFilterForm;
