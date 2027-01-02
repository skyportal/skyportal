import {
  alpha,
  decomposeColor,
  hslToRgb,
  useTheme,
} from "@mui/material/styles";
import { useGetProfileQuery, useIsReadOnly } from "../../ducks/profile";
import { useEffect, useMemo, useRef, useState } from "react";

import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import { makeStyles } from "tss-react/mui";
import Box from "@mui/material/Box";
import Slider from "@mui/material/Slider";
import Select from "@mui/material/Select";
import MenuItem from "@mui/material/MenuItem";
import Menu from "@mui/material/Menu";
import ChevronLeftIcon from "@mui/icons-material/ChevronLeft";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import SaveAsIcon from "@mui/icons-material/SaveAs";
import IconButton from "@mui/material/IconButton";
import Chip from "@mui/material/Chip";
import Switch from "@mui/material/Switch";
import FormControlLabel from "@mui/material/FormControlLabel";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import Checkbox from "@mui/material/Checkbox";
import CircularProgress from "@mui/material/CircularProgress";
import Link from "@mui/material/Link";

import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";

import Form from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";

import { shallowEqual } from "react-redux";

import { showNotification } from "baselayer/components/Notifications";
import { useAppSelector, useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import CollapseToggle from "../analysis/CollapseToggle";
import softButtonsSx from "../softButtons";

import { useGetGroupsQuery } from "../../ducks/groups";
import { useAddAnnotationMutation } from "../../ducks/source";
import {
  photometryApi,
  useFetchSourcePhotometryQuery,
} from "../../ducks/photometry";

import {
  BASE_LAYOUT,
  plotAxisTheme,
  plotCanvasTheme,
  PHOT_ZP,
  LOW_SIGNIFICANCE_SNR,
  smoothing_func,
  mjdnow,
  rgba,
} from "../../utils";
import { isForcedPhotometry } from "../../utils/forcedPhotometry";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetEnumTypesQuery } from "../../ducks/enum_types";
import { useGetAnalysesQuery } from "../../ducks/source";
import AnalysisForm from "../analysis/AnalysisForm";
import { findAnnotationPeriod } from "./annotationPeriod";
import PhotometryCutoutStrip, { CutoutPin } from "./PhotometryCutoutStrip";
import {
  buildModelLightcurveTraces,
  ModelFit,
  modelFitExtent,
} from "./modelLightcurveTraces";
import {
  RequestSpectrumDialog,
  UNSHARED_SPECTRUM,
  unsharedSpectrumTraces,
} from "./UnsharedSpectrumMarkers";
import {
  SpectrumAvailability,
  useGetDataAvailabilityQuery,
} from "../../ducks/dataAccessRequests";
import SolarSystemPlot, {
  SolarSystemControls,
  useSolarSystemPlot,
} from "./SolarSystemPlot";
import PhotometryPlotSkeleton from "./PhotometryPlotSkeleton";
import {
  usePlotAxes,
  withLogTimeSinceT0,
  type PlotAxesState,
} from "./plotAxes";
import { ControlsPanel, MarkerSizeControl } from "./PhotometryControls";
import PhotometryTimeBinControl from "./PhotometryTimeBinControl";
import { getValidationStatus } from "../photometry/PhotometryValidation";
import SEDPlot from "./SEDPlot";
import SeriesChip from "./SeriesChip";
import { FLUX_UNIT_FACTORS } from "./sed";
import { SsoPoint } from "./ssoTransforms";
import ScatterPlotIcon from "@mui/icons-material/ScatterPlot";
import CornerPlot from "./CornerPlot";
import {
  fadesBelowReference,
  fluxExtent,
  fluxLinthresh,
  symlogErrorBars,
  type FluxPoint,
} from "./fluxAxis";
import {
  buildSymlogTicks,
  computeSymlogRange,
  symlogForward,
} from "./symlogAxis";
import {
  binPhotometryInTime,
  binnedPhotometryMagnitude,
  fluxToMagnitude,
  formatTimeBin,
  magnitudeToFlux,
} from "./photometryTimeBins";
import RemovableChip from "../RemovableChip";
import SearchableSelectWidget from "../SearchableSelectWidget";
import EmptyText from "../EmptyText";
import {
  XRAY_QUANTITIES,
  xrayTraces,
  type XrayDataset,
  type XrayQuantity,
} from "../source/xrayPhotometry";
import {
  photometryTabToIndex,
  type PhotometryTabName,
} from "../source/sourcePresets";

const BAND_GROUP_ORDER = [
  "u",
  "g",
  "r",
  "i",
  "z",
  "y",
  "other",
  "radio",
  "x-ray",
];
const XRAY_FILTER_SENTINEL = "__xray__";
const XRAY_QUANTITY_KEYS = Object.keys(XRAY_QUANTITIES) as XrayQuantity[];

const isRadioFilter = (filter: string): boolean =>
  /\d[MG]Hz$|^alma-/i.test(filter || "");

// Survey-specific Sloan-like bandpasses (e.g. ztfg, sdssg, lsstg, ps1::g,
// hsc::r2) folded onto the band they sample. Johnson-Cousins, UV and NIR
// filters, ATLAS c/o, Gaia, clear, etc. go under "other".
export const SLOAN_LIKE =
  /^(?:sdss|ztf|ztf::|lsst|des|skymapper|goto|csp|ps1::|hsc::|megacam6::|keplercam::)([ugrizy])\d?$/;

const bandGroup = (filter: string): string =>
  filter === XRAY_FILTER_SENTINEL
    ? "x-ray"
    : isRadioFilter(filter)
      ? "radio"
      : ((filter || "").toLowerCase().match(SLOAN_LIKE)?.[1] ?? "other");

const OPTICAL_PANEL_DOMAIN = [0.34, 1];
const RADIO_PANEL_DOMAIN = [0, 0.28];
const THREE_PANEL_OPTICAL_DOMAIN = [0.56, 1];
const THREE_PANEL_RADIO_DOMAIN = [0.28, 0.5];
const THREE_PANEL_XRAY_DOMAIN = [0, 0.22];

// Dash styles cycled across overlaid model fits, with a glyph hint for the
// toggle buttons so the button matches its line on the plot.
// Stable empty default for the modelFits prop: a literal `= []` in the
// destructure is a new array each render, which would invalidate the
// effectiveModelFits memo every render → setState-in-effect → render loop.
const EMPTY_MODEL_FITS: ModelFit[] = [];
const FIT_ANALYSIS_TYPES = ["lightcurve_fitting"];
const MODEL_DASHES = ["solid", "dash", "dot", "dashdot"];
const MAX_FIT_MAG_BEYOND_DATA = 2;

// New layouts, keeping the axis ranges already declared. Plotly holds a user's
// zoom only while the declared range it compares against stays put, so a range
// recomputed from new points would hand the axis back to us.
const keepDeclaredRanges = (next: any, current: any): any => {
  if (!current) {
    return next;
  }
  const merged = { ...next };
  ["xaxis", "xaxis2", "yaxis", "yaxis2"].forEach((axis) => {
    if (merged[axis]?.range && current[axis]?.range) {
      merged[axis] = { ...merged[axis], range: current[axis].range };
    }
  });
  return merged;
};

const isPointTrace = (trace: any): boolean =>
  ["detections", "upperLimits"].includes(trace.dataType);

const isTraceShown = (trace: any): boolean =>
  trace.visible === true || trace.visible === undefined;

const extent = (values: number[]): [number, number] | null => {
  let lo = Infinity;
  let hi = -Infinity;
  values.forEach((value) => {
    if (Number.isFinite(value)) {
      lo = Math.min(lo, value);
      hi = Math.max(hi, value);
    }
  });
  return lo <= hi ? [lo, hi] : null;
};

// The photometry stats with their ranges narrowed to the points of `traces`.
// Trace x is an MJD, or seconds since T0 when `logX`; a phase curve keeps its
// own x range.
const statsForTraces = (
  stats: any,
  traces: any[],
  { logX, isPhase }: { logX: boolean; isPhase: boolean },
): any => {
  const out = { ...stats };
  const x = extent(
    traces.flatMap((trace) =>
      logX ? trace.x.filter((value: number) => value > 0) : trace.x,
    ),
  );
  if (x && !isPhase) {
    const [lo, hi] = x;
    if (logX) {
      out.sec_since_t0 = { ...stats.sec_since_t0, range: [lo / 1.2, hi * 1.2] };
    } else {
      const pad = (hi - lo) * 0.05 || 1;
      const range = [lo - pad, hi + pad];
      // The secondary axis is a fixed offset from the MJD axis.
      const [mjd0] = stats.mjd.range;
      out.mjd = { ...stats.mjd, range };
      if (stats.days_ago) {
        const now = stats.days_ago.range[0] + mjd0;
        out.days_ago = {
          ...stats.days_ago,
          range: range.map((mjd) => now - mjd),
        };
      } else {
        const t0 = mjd0 - stats.sec_since_t0.range[0];
        out.sec_since_t0 = {
          ...stats.sec_since_t0,
          range: range.map((mjd) => mjd - t0),
        };
      }
    }
  }
  // Radio points on their own panel are autoranged by Plotly.
  const fluxPoints = traces.flatMap((trace) => trace.fluxPoints ?? []);
  const y = fluxPoints.length
    ? fluxExtent(fluxPoints)
    : extent(
        traces
          .filter((trace) => trace.yaxis !== "y3")
          .flatMap((trace) =>
            trace.y.flatMap((value: number, index: number) => {
              const error = trace.error_y?.array[index] || 0;
              return [value - error, value + error];
            }),
          ),
      );
  if (y) {
    const [min, max] = y;
    const pad = (max - min) * 0.05 || 0.1;
    out.mag = { ...stats.mag, min, max, range: [max + pad, min - pad] };
    out.flux = { ...stats.flux, min, max, range: [min - pad, max + pad] };
  }
  return out;
};

// True when an analysis ran on extinction-corrected (dereddened) photometry, so
// its model overlay is dereddened-native. analysis_parameters may store the flag
// as a bool or a string.
const analysisIsDereddened = (a: any): boolean => {
  const v = a?.analysis_parameters?.correct_extinction;
  return v === true || v === 1 || v === "true" || v === "True" || v === "1";
};
const DASH_GLYPH: Record<string, string> = {
  solid: "──",
  dash: "– –",
  dot: "···",
  dashdot: "–·",
};

// convert any unit to days
const periodUnitDividers: Record<string, number> = {
  minutes: 60.0 * 24.0,
  hours: 24.0,
  days: 1.0,
};

const Plot = createPlotlyComponent(Plotly);

const getPhotometryInstrumentLabel = (point: any) =>
  point.instrument_name || point.instrument || point.telescope || "Unknown";

const CADENCE_SIZE_SCALE: Record<string, number> = {
  "1s": 0.4,
  "1m": 0.7,
  "15m": 1,
  "1h": 1.3,
  "1d": 1.6,
  "7d": 1.9,
  "30d": 2.2,
};
const CADENCE_OPACITY: Record<string, number> = { "1s": 0.35, "1m": 0.6 };
const GREYED_RGB = [170, 170, 170];

const cadenceMarkerSize = (cadence: any, size: number) =>
  CADENCE_SIZE_SCALE[cadence]
    ? Math.max(1, size * CADENCE_SIZE_SCALE[cadence])
    : size;

const greyedFirst = (traces: any[]) =>
  [...traces].sort(
    (a, b) => Number(Boolean(b.greyed)) - Number(Boolean(a.greyed)),
  );

const useStyles = makeStyles()((theme) => ({
  gridItem: {
    display: "flex",
    flexDirection: "column" as const,
    justifyContent: "flex-start",
    alignItems: "left",
    gap: 0,
    width: "100%",
    minWidth: 0,
  },
  controlRow: {
    display: "flex",
    alignItems: "center",
    gap: theme.spacing(1),
  },
  controlLabel: {
    fontSize: "0.875rem",
    fontWeight: 500,
    color: theme.palette.text.secondary,
    whiteSpace: "nowrap",
  },
}));

interface PeriodAnnotationDialogProps {
  obj_id: string;
  period: number;
  periodUnit: string;
}

const PeriodAnnotationDialog = ({
  obj_id,
  period,
  periodUnit,
}: PeriodAnnotationDialogProps) => {
  const dispatch = useAppDispatch();
  const [addAnnotation] = useAddAnnotationMutation();
  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const periodUnits = Object.keys(periodUnitDividers);

  const [dialogOpen, setDialogOpen] = useState(false);
  // to save a period as an annotation, we'll need the user to provide an origin
  // and also to pick groups to save the annotation to
  const schema: any = {
    type: "object",
    properties: {
      period: {
        type: "number",
        title: "Period",
        default: parseFloat(period as unknown as string),
      },
      periodUnitValue: {
        type: "string",
        title: "Unit",
        enum: periodUnits,
        default: periodUnit,
      },
      origin: { type: "string", title: "Origin" },
      groupIDs: {
        type: "array",
        items: {
          type: "string",
          enum: groups?.map((group: any) => group.id.toString()),
        },
        uniqueItems: true,
      },
    },
    required: ["period", "periodUnitValue", "origin", "groupIDs"],
  };

  const validate = (formData: any, errors: any) => {
    if (formData.period <= 0) {
      errors.period.addError("Period must be greater than 0");
    }
    if (formData.origin?.replaceAll(" ", "") === "") {
      errors.origin.addError("Origin must not be empty");
    }
    if (formData.groupIDs?.length === 0) {
      errors.groupIDs.addError("Must select at least one group");
    }
    return errors;
  };

  const submitPeriodAnnotation = async ({ formData }: { formData: any }) => {
    const periodData = {
      origin: formData.origin,
      data: {
        period:
          formData.period / (periodUnitDividers[formData.periodUnitValue] ?? 1),
      },
      group_ids: formData.groupIDs,
    };
    addAnnotation({ sourceID: obj_id, formData: periodData })
      .unwrap()
      .then(() => {
        setDialogOpen(false);
        dispatch(showNotification("Period saved as annotation"));
      })
      .catch(() => {
        dispatch(showNotification("Failed to save period as annotation"));
      });
  };

  return (
    <>
      <Tooltip title="Save period as annotation">
        <IconButton onClick={() => setDialogOpen(true)} size="small">
          <SaveAsIcon />
        </IconButton>
      </Tooltip>

      <Dialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        maxWidth="lg"
      >
        <DialogTitle>Save Period as Annotation</DialogTitle>
        <DialogContent>
          <Form
            schema={schema}
            uiSchema={{
              groupIDs: {
                "ui:widget": SearchableSelectWidget,
                "ui:enumNames": groups?.map((group: any) => group.name),
              },
            }}
            validator={validator}
            customValidate={validate}
            onSubmit={submitPeriodAnnotation as any}
          />
        </DialogContent>
      </Dialog>
    </>
  );
};

interface PhotometryPlotProps {
  obj_id: string;
  dm?: number | null;
  annotations?: any[];
  spectra?: any[];
  gcn_events?: any[];
  duplicates?: any[];
  associated_objs?: any[];
  mode?: string;
  plotStyle?: { height?: string };
  magsys?: string;
  t0?: number | null;
  showExtinctionCorrection?: boolean;
  // Solar-system object flag; enables the geometry-corrected "Solar System" tab.
  is_roid?: boolean;
  // Analysis-service model fits to overlay on the photometry (e.g. NMMA);
  // each carries a per-filter model_lightcurve {filter: [[mjd, med, lo, hi]]}.
  modelFits?: ModelFit[];
  // Axis switches shared with other plots on the page.
  axes?: PlotAxesState;
  // Initial tab driven by the active science-case preset.
  defaultTab?: PhotometryTabName;
  // Guided mode collapses dense plot options behind a toggle.
  guided?: boolean;
  showSed?: boolean;
  // X-ray photometry datasets stacked alongside Optical and Radio on the shared time axis.
  xrayDatasets?: XrayDataset[];
  // Set false when the source only has X-ray datasets and no optical/radio photometry.
  hasOpticalPhotometry?: boolean;
}

const EMPTY_XRAY_DATASETS: XrayDataset[] = [];

const PhotometryPlot = ({
  obj_id,
  dm = null,
  annotations = [],
  spectra = [],
  gcn_events = [],
  duplicates = [],
  associated_objs,
  mode = "desktop",
  plotStyle = { height: "65vh" },
  magsys = "ab",
  t0 = null,
  showExtinctionCorrection = false,
  is_roid = false,
  modelFits = EMPTY_MODEL_FITS,
  axes,
  defaultTab,
  guided = false,
  showSed = true,
  xrayDatasets = EMPTY_XRAY_DATASETS,
  hasOpticalPhotometry = true,
}: PhotometryPlotProps) => {
  const muiTheme = useTheme();
  const axisTheme = useMemo(() => plotAxisTheme(muiTheme), [muiTheme]);
  const { classes } = useStyles();

  const { data: profile } = useGetProfileQuery();
  const isReadOnly = useIsReadOnly();
  const { data: config } = useGetConfigQuery() as { data: any };
  const { data: enumTypes } = useGetEnumTypesQuery();
  const dispatch = useAppDispatch();
  const [runFitOpen, setRunFitOpen] = useState(false);

  // Analysis-service model fits to overlay (self-fetched unless passed in).
  const { data: objAnalyses } = useGetAnalysesQuery({
    analysis_resource_type: "obj",
    params: { objID: obj_id },
  });
  const effectiveModelFits = useMemo<ModelFit[]>(() => {
    const base: ModelFit[] = modelFits?.length
      ? modelFits
      : ((objAnalyses as any[]) || [])
          .filter(
            (a) =>
              a.obj_id === obj_id &&
              (a.model_lightcurve || a.model_lightcurves),
          )
          .flatMap((a): ModelFit[] => {
            // Grouped fit: one analysis holds several models
            // ({model: {filter: pts}}) -> one toggle entry per model.
            if (
              a.model_lightcurves &&
              typeof a.model_lightcurves === "object"
            ) {
              return Object.entries(a.model_lightcurves).map(
                ([model, mlc]) => ({
                  id: `${a.id}:${model}`,
                  label: model,
                  baseLabel: model, // groups runs of the same model
                  model_lightcurve: mlc as any,
                  analysisId: a.id, // for the on-demand corner fetch
                  model, // key into data.posteriors
                  createdAt: a.created_at,
                  nDet: a.n_detections,
                  dereddened: analysisIsDereddened(a),
                }),
              );
            }
            // Single-model analysis: label by the model (real fits carry
            // analysis_parameters.source; uploads set model_name).
            return [
              {
                id: a.id,
                label:
                  a.analysis_parameters?.source ||
                  a.model_name ||
                  a.analysis_service_name,
                baseLabel:
                  a.analysis_parameters?.source ||
                  a.model_name ||
                  a.analysis_service_name,
                model_lightcurve: a.model_lightcurve,
                analysisId: a.id,
                // no `model` key -> single fit uses data.posterior_samples
                createdAt: a.created_at,
                nDet: a.n_detections,
                dereddened: analysisIsDereddened(a),
              },
            ];
          });
    // When a source has several runs of the same model, the bare model name
    // collides — append the run date (and detection count) so each run is its
    // own distinguishable, independently-toggleable entry.
    const labelCounts = base.reduce<Record<string, number>>((acc, f) => {
      acc[f.label || ""] = (acc[f.label || ""] || 0) + 1;
      return acc;
    }, {});
    const disambiguated = base.map((f) => {
      if ((labelCounts[f.label || ""] || 0) <= 1) return f;
      const date = f.createdAt ? String(f.createdAt).slice(0, 10) : null;
      const parts = [date, f.nDet ? `${f.nDet} det` : null].filter(Boolean);
      if (!parts.length) return f;
      return {
        ...f,
        label: `${f.label} · ${parts.join(", ")}`,
      };
    });
    // A second pass guarantees uniqueness if same-day runs share a detection
    // count (fall back to the analysis id).
    const seen: Record<string, number> = {};
    const unique = disambiguated.map((f) => {
      const key = f.label || "";
      seen[key] = (seen[key] || 0) + 1;
      return seen[key] > 1 ? { ...f, label: `${f.label} #${f.analysisId}` } : f;
    });
    // Assign a stable id + dash per model so several can be toggled/shown at
    // once and still be told apart when they share a filter color.
    return unique.map((f, i) => ({
      ...f,
      id: f.id ?? i,
      dash: f.dash || MODEL_DASHES[i % MODEL_DASHES.length]!,
    }));
  }, [objAnalyses, modelFits, obj_id]);

  // Collapse runs of the same model into one row. Each group keeps every run
  // (latest first); the user toggles the model on/off and picks which run shows.
  const modelGroups = useMemo(() => {
    const groups = new Map<
      string,
      { key: string; model: string; runs: ModelFit[] }
    >();
    effectiveModelFits.forEach((f) => {
      const key = String(f.model ?? f.baseLabel ?? f.label);
      if (!groups.has(key)) {
        groups.set(key, {
          key,
          model: String(f.baseLabel ?? f.label),
          runs: [],
        });
      }
      groups.get(key)!.runs.push(f);
    });
    groups.forEach((g) =>
      g.runs.sort((a, b) =>
        String(b.createdAt || "").localeCompare(String(a.createdAt || "")),
      ),
    );
    return Array.from(groups.values());
  }, [effectiveModelFits]);

  // Per-model toggle (spectroscopy-style buttons). Default: all OFF — the user
  // opts a model in rather than overlaying every fit on load.
  const [shownModels, setShownModels] = useState<Set<string>>(new Set());
  // Which run is displayed per model group (group key -> fit id). Absent => latest.
  const [selectedRun, setSelectedRun] = useState<
    Record<string, number | string>
  >({});
  const [runMenu, setRunMenu] = useState<{
    anchor: HTMLElement;
    key: string;
  } | null>(null);

  const selectedFitFor = (g: { key: string; runs: ModelFit[] }) =>
    g.runs.find((r) => r.id === selectedRun[g.key]) || g.runs[0]!;

  // Short, human label for one run in the picker: date + time (so same-day
  // runs are distinguishable) plus the detection count when available.
  const runShort = (r: ModelFit) => {
    const iso = r.createdAt ? String(r.createdAt) : null;
    const dt = iso ? `${iso.slice(0, 10)} ${iso.slice(11, 16)}` : null;
    const parts = [dt, r.nDet ? `${r.nDet} det` : null].filter(Boolean);
    return parts.length ? parts.join(", ") : `#${r.analysisId}`;
  };

  // Index of the currently-shown run within a group; cycle steps prev/next
  // (wrapping) so many runs can be flipped through without a long menu.
  const runIndex = (g: { key: string; runs: ModelFit[] }) =>
    Math.max(
      0,
      g.runs.findIndex((r) => r.id === selectedFitFor(g).id),
    );
  const cycleRun = (g: { key: string; runs: ModelFit[] }, dir: number) => {
    const i = runIndex(g);
    const next = g.runs[(i + dir + g.runs.length) % g.runs.length]!;
    setSelectedRun((prev) => ({ ...prev, [g.key]: next.id! }));
    setShownModels((prev) => new Set(prev).add(g.key));
    // If this row's corner is open, follow the cycle.
    if (corner && corner.key === g.key) openCorner(next, g.key);
  };

  const shownModelFits = useMemo<ModelFit[]>(
    () =>
      modelGroups
        .filter((g) => shownModels.has(g.key))
        .map((g) => selectedFitFor(g))
        .filter(Boolean) as ModelFit[],
    [modelGroups, shownModels, selectedRun],
  );

  // On-demand corner plot: posterior samples are heavy, so they're not in the
  // analyses list — fetch the one analysis's full data when the user opens it.
  const [corner, setCorner] = useState<any>(null);
  // `groupKey` ties an open corner to its model row, so cycling/selecting a
  // different run for that row re-fetches and updates the dialog live.
  const openCorner = async (f: any, groupKey?: string) => {
    setCorner({
      title: f.label,
      key: groupKey,
      loading: true,
      posterior: null,
    });
    try {
      const resp = await fetch(
        `/api/obj/${obj_id}/analysis/${f.analysisId}?includeAnalysisData=true`,
        { credentials: "same-origin" },
      );
      const j = await resp.json();
      const adata = j?.data?.data || {};
      const posterior = f.model
        ? (adata.posteriors || {})[f.model]
        : adata.posterior_samples;
      setCorner({
        title: f.label,
        key: groupKey,
        loading: false,
        posterior: posterior || null,
      });
    } catch (e) {
      setCorner({
        title: f.label,
        key: groupKey,
        loading: false,
        posterior: null,
      });
    }
  };

  const photometryParams = useMemo<any>(() => {
    // "both" so the flux view can plot the measured flux. A magnitude cannot
    // express a non-detection, whose flux is at or below zero.
    const params: any = { magsys, format: "both" };
    // Fetch per-point extinction when the toggle is on, or when a dereddened
    // model fit exists (so its overlay can be re-reddened to the observed data).
    if (
      showExtinctionCorrection ||
      effectiveModelFits.some((f) => f.dereddened)
    ) {
      params.includeExtinction = true;
    }
    return params;
  }, [magsys, showExtinctionCorrection, effectiveModelFits]);

  const { data: mainPhotometry } = useFetchSourcePhotometryQuery(
    { id: obj_id, params: photometryParams },
    { skip: !obj_id },
  );

  const duplicateOptions = useMemo(() => {
    const allDuplicates = [...(duplicates || []), ...(associated_objs || [])];
    const uniqueDuplicates: any[] = [];
    const seenObjIds = new Set();
    allDuplicates.forEach((dup) => {
      if (!seenObjIds.has(dup.obj_id)) {
        uniqueDuplicates.push(dup);
        seenObjIds.add(dup.obj_id);
      }
    });
    return uniqueDuplicates;
  }, [duplicates, associated_objs]);
  const [selectedDuplicates, setSelectedDuplicates] = useState<any[]>(
    associated_objs?.map((a) => a.obj_id) || [],
  );
  const prevAssociatedIdsRef = useRef<Set<string>>(
    new Set(associated_objs?.map((a) => a.obj_id) || []),
  );
  useEffect(() => {
    const nextIds = new Set((associated_objs || []).map((a) => a.obj_id));
    const added = [...nextIds].filter(
      (id) => !prevAssociatedIdsRef.current.has(id),
    );
    const removed = [...prevAssociatedIdsRef.current].filter(
      (id) => !nextIds.has(id),
    );
    prevAssociatedIdsRef.current = nextIds;
    if (added.length > 0 || removed.length > 0) {
      const removedSet = new Set(removed);
      setSelectedDuplicates((prev) => {
        const next = prev.filter((id) => !removedSet.has(id));
        added.forEach((id) => {
          if (!next.includes(id)) {
            next.push(id);
          }
        });
        return next;
      });
    }
  }, [associated_objs]);

  const duplicatesPhotometryById = useAppSelector((state) => {
    const result: Record<string, any> = {};
    selectedDuplicates.forEach((dup) => {
      result[dup] = photometryApi.endpoints.fetchSourcePhotometry.select({
        id: dup,
        params: photometryParams,
      })(state as any).data;
    });
    return result;
  }, shallowEqual);

  // Combined map of obj_id -> photometry array, mirroring the old store slice.
  const photometry = useMemo<Record<string, any>>(
    () => ({
      [obj_id]: mainPhotometry,
      ...duplicatesPhotometryById,
    }),
    [obj_id, mainPhotometry, duplicatesPhotometryById],
  );

  // Per-filter Galactic A_lambda (mag), present on the points when the
  // photometry query includes extinction. Used to shift model overlays into
  // whatever extinction frame the plot is currently showing.
  const extinctionByFilter = useMemo<Record<string, number>>(() => {
    const out: Record<string, number> = {};
    (mainPhotometry || []).forEach((p: any) => {
      if (p?.filter != null && typeof p.extinction === "number") {
        out[p.filter] = p.extinction;
      }
    });
    return out;
  }, [mainPhotometry]);

  const [data, setData] = useState<any>(null);
  const [plotData, setPlotData] = useState<any>(null);
  // Plotly toggles trace.visible in place on a legend click; bumped so the
  // band-group chips re-read it.
  const [, setLegendRevision] = useState(0);

  const [selectedXrayQuantity, setSelectedXrayQuantity] =
    useState<XrayQuantity>("energy_flux");
  const availableXrayQuantities = useMemo(
    () =>
      XRAY_QUANTITY_KEYS.filter((key) =>
        xrayDatasets.some((dataset) => dataset.quantity === key),
      ),
    [xrayDatasets],
  );
  const displayedXrayQuantity = availableXrayQuantities.includes(
    selectedXrayQuantity,
  )
    ? selectedXrayQuantity
    : availableXrayQuantities[0];
  const xrayReferences = useMemo(
    () => [
      ...new Set(
        xrayDatasets.flatMap((dataset) =>
          dataset.quantity === displayedXrayQuantity && dataset.reference
            ? [dataset.reference]
            : [],
        ),
      ),
    ],
    [xrayDatasets, displayedXrayQuantity],
  );

  const solarSystemPoints = useMemo<SsoPoint[]>(
    () =>
      (mainPhotometry || [])
        .filter(
          (p: any) =>
            p?.mag != null &&
            p?.altdata?.rh != null &&
            p?.altdata?.delta != null &&
            p?.altdata?.phase != null,
        )
        .map((p: any) => ({
          time: p.mjd,
          mag: p.mag,
          magerr: p.magerr ?? 0,
          band: (p.filter || "").replace(/^ztf/i, "") || p.filter,
          rh: p.altdata.rh,
          delta: p.altdata.delta,
          phase: p.altdata.phase,
          // Validation doubles as masking: shown on the plot, never fitted.
          rejected: getValidationStatus(p) === "rejected",
        })),
    [mainPhotometry],
  );
  const defaultTabIndex = photometryTabToIndex(
    defaultTab,
    is_roid && solarSystemPoints.length > 0,
  );
  const [tabIndex, setTabIndex] = useState(defaultTabIndex);
  const [showGuidedControls, setShowGuidedControls] = useState(false);

  useEffect(() => {
    setTabIndex(defaultTabIndex);
  }, [defaultTabIndex]);

  useEffect(() => {
    if (!guided) setShowGuidedControls(false);
  }, [guided]);
  const [markerSize, setMarkerSize] = useState<any>(6);
  const [selectedCadence, setSelectedCadence] = useState("all");
  const cadences = useMemo(
    () =>
      Object.keys(CADENCE_SIZE_SCALE).filter((cadence) =>
        Object.values(data || {}).some(
          (points: any) => points[0]?.origin === cadence,
        ),
      ),
    [data],
  );
  const isGreyed = (cadence: any) =>
    selectedCadence !== "all" &&
    CADENCE_SIZE_SCALE[cadence] !== undefined &&
    cadence !== selectedCadence;

  // Needs per-point geometry (rh/delta/phase in altdata, from BOOM) to fill in.
  const isSolarSystemTab = is_roid && tabIndex === 4;
  const isSedTab = tabIndex === 3;
  const isLightCurveTab = !isSolarSystemTab && !isSedTab;
  const sedMeasurements = useMemo(
    () =>
      isSedTab
        ? [obj_id, ...selectedDuplicates]
            .flatMap((id) => photometry[id] || [])
            .filter((p: any) => getValidationStatus(p) !== "rejected")
        : [],
    [isSedTab, obj_id, selectedDuplicates, photometry],
  );
  // The outburst statistic is the broker's, not ours: it is computed against the
  // object's fitted phase curve over the whole archive and stored on the
  // annotation, so the plot shows that number rather than deriving its own.
  const outburstAnnotation = (annotations || []).find(
    (a: any) => Array.isArray(a?.data?.points) && a.data.points.length > 0,
  );
  const brokerOutburst = useMemo(
    () =>
      outburstAnnotation
        ? {
            origin: outburstAnnotation.origin as string,
            sigma:
              typeof outburstAnnotation.data.outburst_sigma === "number"
                ? outburstAnnotation.data.outburst_sigma
                : null,
            points: outburstAnnotation.data.points as {
              jd: number;
              sigma: number;
            }[],
          }
        : null,
    [outburstAnnotation],
  );

  const solarSystemCtrl = useSolarSystemPlot(solarSystemPoints, brokerOutburst);

  const [period, setPeriod] = useState<any>(1);
  const [periodUnit, setPeriodUnit] = useState("days");
  const [phase, setPhase] = useState(2);
  const [smoothing, setSmoothing] = useState<any>(0);

  const [photStats, setPhotStats] = useState<any>(null);
  const [layouts, setLayouts] = useState<any>({});
  // Passed to Plotly as uirevision. The layout prop is rebuilt on every render,
  // and Plotly.react re-applies the declared axis ranges unless this is
  // unchanged. Bumped only where the user's view is meant to reset.
  const [layoutRevision, setLayoutRevision] = useState(0);
  // Whether the view on screen is one the user dragged to rather than the one
  // we declared. While it is, the declared ranges are held still.
  const userZoomed = useRef(false);

  const filter2color = useMemo<any>(() => {
    if (!config?.bandpassesColors) return null;
    const frequencies = [
      ...new Set<number>(
        Object.values(photometry)
          .flat()
          .map((point: any) => point?.altdata?.frequency_ghz)
          .filter(Boolean),
      ),
    ].sort((a, b) => a - b);
    const hueStep = 280 / Math.max(frequencies.length - 1, 1);
    return {
      ...config.bandpassesColors,
      ...Object.fromEntries(
        frequencies.map((frequency, i) => [
          `${frequency}GHz`,
          decomposeColor(hslToRgb(`hsl(${i * hueStep}, 70%, 42%)`)).values,
        ]),
      ),
    };
  }, [config, photometry]);

  const [layoutReset, setLayoutReset] = useState(false);

  // Kept stable: Plotly rebuilds the whole plot (losing e.g. the legend's
  // scroll position) whenever the config changes between renders.
  const plotConfig = useMemo(
    () => ({
      // scrollZoom: true, // this is not working properly, creating issues when we are around the default zooming level. TOFIX
      responsive: true,
      displaylogo: false,
      showAxisDragHandles: false,
      // the native autoScale2d and resetScale2d buttons are not working
      // as they are not resetting to the specified ranges
      // so, we remove them and add our own
      modeBarButtonsToRemove: [
        "autoScale2d",
        "resetScale2d",
        "select2d",
        "lasso2d",
      ],
      modeBarButtonsToAdd: [
        {
          name: "Reset",
          icon: Plotly.Icons.home,
          click: () => {
            userZoomed.current = false;
            setLayoutReset(true);
          },
        },
      ],
    }),
    [],
  );

  const [t0Max, setT0Max] = useState(mjdnow());
  const [plotAxes, setPlotAxes] = usePlotAxes(axes);
  const t0InRange = !t0 || t0 < t0Max;
  const displayXAxisSinceT0 = plotAxes.sinceT0 && t0InRange;
  const displayXAxisInlog = plotAxes.logTime && t0InRange;
  const displayFluxAxisInLog = plotAxes.logFlux;
  const xrayResult = useMemo(
    () =>
      displayedXrayQuantity
        ? xrayTraces(xrayDatasets, displayedXrayQuantity, {
            t0: t0 && displayXAxisInlog ? t0 : null,
            logFlux: displayFluxAxisInLog,
          })
        : { traces: [], hidden: 0 },
    [
      xrayDatasets,
      displayedXrayQuantity,
      t0,
      displayXAxisInlog,
      displayFluxAxisInLog,
    ],
  );
  const [fluxUnit, setFluxUnit] = useState<string>("µJy");
  const [timeBinMinutes, setTimeBinMinutes] = useState(0);
  const [showNonDetections, setShowNonDetections] = useState(true);
  const [showForcedPhotometry, setshowForcedPhotometry] = useState(true);
  // A measurement below this is shown as an upper limit unless asked for.
  const [showLowSignificance, setShowLowSignificance] = useState(false);
  // Plot the measured flux in the flux view, including the zero and negative
  // values a magnitude cannot represent. On by default only for a source that
  // fades below its reference, until the user picks.
  const [negativeFluxChoice, setNegativeFluxChoice] = useState<boolean | null>(
    null,
  );
  const fadesBelow = useMemo(
    () => fadesBelowReference(mainPhotometry || []),
    [mainPhotometry],
  );
  const showNegativeFlux = negativeFluxChoice ?? fadesBelow;
  const [showOnlyValidated, setShowOnlyValidated] = useState(false);
  const [showOnlyWithCutouts, setShowOnlyWithCutouts] = useState(false);

  // A log axis has no place for negative flux, so the optical panel then uses a
  // symmetric log scale.
  const isSymlogFlux = (stats: any, plotType: any): boolean =>
    plotType === "flux" &&
    showNegativeFlux &&
    displayFluxAxisInLog &&
    Boolean(stats?.hasOptical);
  // The flux range the user zoomed to, for its symlog ticks; it holds for one
  // layout revision.
  const [fluxZoom, setFluxZoom] = useState<{
    revision: number;
    range: [number, number];
  } | null>(null);

  const [initialized, setInitialized] = useState(false);

  const [defaultVisibleFilters, setDefaultVisibleFilters] = useState<any>(null);
  const [appliedDefaultVisibleFilters, setAppliedDefaultVisibleFilters] =
    useState(false);

  const daysToSec = (days: number) => days * 24 * 60 * 60;

  // Radio points go without an error, so none of them is left out of the range.
  const toFluxPoint = (point: any, bar: number): FluxPoint => {
    const unitFactor = FLUX_UNIT_FACTORS[fluxUnit] ?? 1;
    return {
      value: point.fluxDisplay,
      bar,
      ...(point.measuredFluxerr != null &&
        !isRadioFilter(point.filter) && {
          flux: point.measuredFlux * unitFactor,
          error: point.measuredFluxerr * unitFactor,
        }),
    };
  };

  const preparePhotometry = (
    photometryData: any[],
    distance_modulus: any,
    showExtinctionCorrectionValue: any,
    showLowSignificanceValue: boolean,
    showNegativeFluxValue: boolean,
  ): [any[], any] => {
    const stats: any = {
      mag: {
        min: 100,
        max: 0,
        range: [100, 0],
      },
      flux: {
        min: 100,
        max: 0,
        range: [0, 100],
      },
      mjd: {
        min: 100000,
        max: 0,
        extra: [100000, 0],
      },
    };
    stats[t0 && displayXAxisSinceT0 ? "sec_since_t0" : "days_ago"] = {
      min: t0 && displayXAxisSinceT0 ? 0 : 100000,
      max: 0,
      extra: [t0 && displayXAxisSinceT0 ? 0 : 100000, 0],
    };

    const now = mjdnow();
    const fluxUnitFactor = FLUX_UNIT_FACTORS[fluxUnit] ?? 1;
    const xrayEpochs = displayedXrayQuantity
      ? xrayDatasets.flatMap((dataset) =>
          dataset.quantity === displayedXrayQuantity ? dataset.epochs : [],
        )
      : [];
    stats.hasRadio = photometryData.some((point) =>
      isRadioFilter(point.filter),
    );
    stats.hasOptical = photometryData.some(
      (point) => !isRadioFilter(point.filter),
    );
    stats.hasXray = xrayEpochs.length > 0;

    const fluxPoints: FluxPoint[] = [];
    const newPhotometryData = photometryData.map((point) => {
      const newPoint = { ...point };
      const isCorrected =
        showExtinctionCorrectionValue && point.extinction != null;
      const { frequency_ghz, bandwidth_ghz } = point.altdata ?? {};
      if (frequency_ghz) {
        newPoint.filter = `${frequency_ghz}GHz`;
      }
      if (stats.days_ago) {
        newPoint.days_ago = now - newPoint.mjd;
      } else if (displayXAxisInlog) {
        newPoint.sec_since_t0 = daysToSec(newPoint.mjd - t0!);
      } else {
        newPoint.sec_since_t0 = newPoint.mjd - t0!;
      }
      if (newPoint.mag !== null) {
        const measurement = magnitudeToFlux(
          newPoint.mag,
          newPoint.magerr,
          PHOT_ZP,
        );
        newPoint.flux = measurement.flux;
        newPoint.fluxerr = measurement.error;
        newPoint.snr = newPoint.flux / newPoint.fluxerr;
        if (newPoint.snr < 0) {
          newPoint.snr = null;
        }
        // A faint measurement is real data but not a detection, so by default it
        // is drawn at its limiting magnitude; the toggle re-runs this with the
        // measured value instead.
        if (
          !showLowSignificanceValue &&
          newPoint.snr !== null &&
          newPoint.snr < LOW_SIGNIFICANCE_SNR
        ) {
          newPoint.limiting_mag ??= fluxToMagnitude(
            5 * newPoint.fluxerr,
            newPoint.fluxerr,
            PHOT_ZP,
          ).value;
          newPoint.mag = null;
          newPoint.flux = 10 ** (-0.4 * (newPoint.limiting_mag - PHOT_ZP));
          newPoint.fluxerr = 0;
          newPoint.snr = null;
        }
      } else {
        newPoint.flux = 10 ** (-0.4 * (newPoint.limiting_mag - PHOT_ZP));
        newPoint.fluxerr = 0;
        newPoint.snr = null;
      }
      let magViewFlux = newPoint.flux;
      let magViewFluxerr = newPoint.fluxerr;
      // The measured flux keeps the sign a magnitude cannot carry, so a
      // non-detection sits at or below zero rather than at its limit. Rescaled
      // from the response zeropoint onto PHOT_ZP, the scale the values derived
      // from the magnitude above are on.
      if (point.flux !== null && point.flux !== undefined) {
        const zpScale = 10 ** (-0.4 * ((point.zp ?? PHOT_ZP) - PHOT_ZP));
        newPoint.measuredFlux = point.flux * zpScale;
        newPoint.measuredFluxerr = (point.fluxerr ?? 0) * zpScale;
        if (showNegativeFluxValue) {
          newPoint.flux = newPoint.measuredFlux;
          newPoint.fluxerr = newPoint.measuredFluxerr;
        }
      }
      // Rescale to the selected flux unit (snr is a ratio, so it is unaffected).
      if (fluxUnitFactor !== 1) {
        newPoint.flux *= fluxUnitFactor;
        newPoint.fluxerr *= fluxUnitFactor;
        magViewFlux *= fluxUnitFactor;
        magViewFluxerr *= fluxUnitFactor;
        if (newPoint.flux_corr !== undefined && newPoint.flux_corr !== null) {
          newPoint.flux_corr *= fluxUnitFactor;
        }
      }
      newPoint.streams = (newPoint.streams || [])
        .map((stream: any) => stream?.name || stream)
        .filter(
          (value: any, index: number, self: any[]) =>
            self.indexOf(value) === index,
        );
      // also, we only want to keep the stream names that are not substrings of others
      // for example, if we have a stream called 'ZTF Public', we don't want to keep
      // 'ZTF Public+Partnership' because it's a substring of 'ZTF Public'.
      newPoint.streams = newPoint.streams.filter((name: any) => {
        const names = newPoint.streams.filter(
          (c: any) => c !== name && c.includes(name),
        );
        return names.length === 0;
      });
      const utcDate = new Date((newPoint.mjd - 40587) * 86400000);
      newPoint.text = `MJD: ${newPoint.mjd.toFixed(6)}<br>UTC: ${utcDate
        .toISOString()
        .slice(0, 19)
        .replace("T", " ")}`;

      if (newPoint.sec_since_t0 != null) {
        newPoint.text += displayXAxisInlog
          ? `<br>T-T0: ${newPoint.sec_since_t0.toLocaleString("en-US", {
              maximumFractionDigits: 0,
            })} s`
          : `<br>T-T0: ${newPoint.sec_since_t0.toLocaleString("en-US", {
              maximumFractionDigits: 3,
            })} d`;
      }

      if (newPoint.mag) {
        const magToShow = isCorrected ? newPoint.mag_corr : newPoint.mag;
        const magLabel = isCorrected ? "Mag (corrected)" : "Mag";

        newPoint.text += `
        <br>${magLabel}: ${magToShow.toFixed(3)}
        <br>Magerr: ${newPoint.magerr ? newPoint.magerr.toFixed(3) : "NaN"}
        `;
        if (isCorrected) {
          newPoint.text += `<br>Extinction: ${newPoint.extinction.toFixed(3)}`;
        }
        if (distance_modulus) {
          newPoint.text += `<br>m - DM: ${(
            magToShow - distance_modulus
          ).toFixed(3)}`;
        }
      }

      const fluxLabel = `${
        isCorrected ? "Flux (corrected)" : "Flux"
      } (${fluxUnit})`;
      const fluxText = (flux: number, fluxerr: number, hasError: boolean) => {
        const fluxToShow = isCorrected ? newPoint.flux_corr : flux;
        return `
        <br>Limiting Mag: ${
          newPoint.limiting_mag ? newPoint.limiting_mag.toFixed(3) : "NaN"
        }
        <br>${fluxLabel}: ${Number.isFinite(fluxToShow) ? fluxToShow.toFixed(3) : "NaN"}
      ${hasError ? `<br>Fluxerr: ${fluxerr.toFixed(3) || "NaN"}` : ""}`;
      };
      const textBeforeFlux = newPoint.text;
      newPoint.text = "";
      if (newPoint.obj_id && newPoint.obj_id !== obj_id) {
        newPoint.text += `<br>Object: ${newPoint.obj_id}`;
      }
      newPoint.text += `
        <br>Filter: ${newPoint.filter}${
          bandwidth_ghz ? ` (bandwidth ${bandwidth_ghz} GHz)` : ""
        }
        <br>Instrument: ${getPhotometryInstrumentLabel(newPoint)}
      `;
      if ([null, undefined, "", "None"].includes(newPoint.origin) === false) {
        newPoint.text += `<br>Origin: ${newPoint.origin}`;
      }
      if (
        [null, undefined, "", "None", "undefined"].includes(
          newPoint.altdata?.exposure,
        ) === false
      ) {
        newPoint.text += `<br>Exposure: ${newPoint.altdata?.exposure || ""}`;
      }
      if (newPoint.snr) {
        newPoint.text += `<br>SNR: ${newPoint.snr.toFixed(3)}`;
      }
      if (newPoint.streams.length > 0) {
        newPoint.text += `<br>Streams: ${newPoint.streams.join(", ")}`;
      }
      // Only where there is an alert to show: a follow-up point or a forced
      // photometry epoch has no image behind it, and offering one there sends
      // the reader looking for something that does not exist.
      if (newPoint.altdata?.candid) {
        newPoint.text += "<br><i>Click to pin its cutouts</i>";
      }

      // The magnitude view describes a non-detection by its limit, whatever the
      // flux view shows.
      newPoint.magText =
        textBeforeFlux +
        fluxText(magViewFlux, magViewFluxerr, Boolean(newPoint.mag)) +
        newPoint.text;
      newPoint.text =
        textBeforeFlux +
        fluxText(
          newPoint.flux,
          newPoint.fluxerr,
          Boolean(
            newPoint.mag ||
            (showNegativeFluxValue && newPoint.measuredFlux != null),
          ),
        ) +
        newPoint.text;

      // Store display values for plotting
      newPoint.magDisplay = isCorrected ? newPoint.mag_corr : newPoint.mag;
      newPoint.fluxDisplay = isCorrected ? newPoint.flux_corr : newPoint.flux;

      const inMainPanel = !stats.hasOptical || !isRadioFilter(newPoint.filter);
      if (inMainPanel) {
        stats.mag.min = Math.min(
          stats.mag.min,
          newPoint.magDisplay || newPoint.limiting_mag,
        );
        stats.mag.max = Math.max(
          stats.mag.max,
          newPoint.magDisplay || newPoint.limiting_mag,
        );
        fluxPoints.push({
          ...toFluxPoint(
            newPoint,
            showNegativeFluxValue ? newPoint.fluxerr : 0,
          ),
          value: newPoint.fluxDisplay || newPoint.fluxerr,
        });
      }
      stats.mjd.min = Math.min(stats.mjd.min, newPoint.mjd);
      stats.mjd.max = Math.max(stats.mjd.max, newPoint.mjd);
      if (newPoint.days_ago) {
        stats.days_ago.min = Math.min(stats.days_ago.min, newPoint.days_ago);
        stats.days_ago.max = Math.max(stats.days_ago.max, newPoint.days_ago);
      } else {
        stats.sec_since_t0.min = Math.min(
          stats.sec_since_t0.min,
          newPoint.sec_since_t0,
        );
        stats.sec_since_t0.max = Math.max(
          stats.sec_since_t0.max,
          newPoint.sec_since_t0,
        );
      }

      return newPoint;
    });

    for (const epoch of xrayEpochs) {
      stats.mjd.min = Math.min(stats.mjd.min, epoch.mjd);
      stats.mjd.max = Math.max(stats.mjd.max, epoch.mjd);
      if (stats.days_ago) {
        const dAgo = now - epoch.mjd;
        stats.days_ago.min = Math.min(stats.days_ago.min, dAgo);
        stats.days_ago.max = Math.max(stats.days_ago.max, dAgo);
      } else if (t0 != null) {
        const dt = displayXAxisInlog
          ? daysToSec(epoch.mjd - t0)
          : epoch.mjd - t0;
        if (!displayXAxisInlog || dt > 0) {
          stats.sec_since_t0.min = Math.min(stats.sec_since_t0.min, dt);
          stats.sec_since_t0.max = Math.max(stats.sec_since_t0.max, dt);
        }
      }
    }

    setT0Max(stats.mjd.max);
    stats.mag.range = [stats.mag.max * 1.02, stats.mag.min * 0.98];
    stats.mjd.range = [
      t0 && displayXAxisSinceT0 ? t0 - 1 : stats.mjd.min - 1,
      // don't pad past the present unless a point is already past it
      stats.mjd.max < now
        ? Math.min(stats.mjd.max + 1, now)
        : stats.mjd.max + 1,
    ];
    if (stats.days_ago) {
      stats.days_ago.range = stats.mjd.range.map((mjd: number) => now - mjd);
    } else if (displayXAxisInlog) {
      stats.sec_since_t0.range =
        !stats.hasOptical &&
        !stats.hasRadio &&
        Number.isFinite(stats.sec_since_t0.min) &&
        stats.sec_since_t0.min > 0
          ? [stats.sec_since_t0.min * 0.8, stats.sec_since_t0.max * 1.2]
          : [-daysToSec(1), stats.sec_since_t0.max + daysToSec(1)];
    } else {
      stats.sec_since_t0.range = stats.mjd.range.map(
        (mjd: number) => mjd - t0!,
      );
    }
    const [fluxMin, fluxMax] = fluxExtent(fluxPoints) ?? [Infinity, -Infinity];
    stats.flux.min = Math.min(stats.flux.min, fluxMin);
    stats.flux.max = Math.max(stats.flux.max, fluxMax);
    const fluxPad = showNegativeFluxValue
      ? (stats.flux.max - stats.flux.min) * 0.05
      : fluxUnitFactor;
    stats.flux.range = [stats.flux.min - fluxPad, stats.flux.max + fluxPad];
    stats.flux.linthresh = fluxLinthresh(fluxPoints);

    return [newPhotometryData, stats];
  };

  const groupPhotometry = (photometryData: any[]) => {
    // before grouping, we compute the max and min for mag, flux, and days or sec since T0
    // we will use these values to set the range of the plot
    const groupedPhotometry = photometryData.reduce((acc: any, point: any) => {
      const instrumentLabel = getPhotometryInstrumentLabel(point);
      let key = `${instrumentLabel}/${point.filter}`;
      if (
        point?.origin !== "None" &&
        point.origin !== "" &&
        point.origin !== null &&
        point.origin !== undefined
      ) {
        // the origin is less relevant, so we crop it to not have more than 23 characters + 3 x ...
        const remaining = 23 - key.length;
        if (remaining < point.origin.length) {
          key += `/${point.origin.substring(0, Math.max(remaining - 3, 3))}...`;
        } else {
          key += `/${point.origin}`;
        }
      }
      // other objects' traces are listed under their id in the legend
      if (point.obj_id !== obj_id) {
        key = `${point.obj_id}/${key}`;
      }
      if (!acc[key]) {
        acc[key] = [];
      }
      acc[key].push(point);
      return acc;
    }, {});

    return groupedPhotometry;
  };

  const tabToPlotType = (tabValue: number) => {
    if (tabValue === 0) {
      return "mag";
    }
    if (tabValue === 1) {
      return "flux";
    }
    if (tabValue === 2) {
      return "period";
    }
    return null;
  };

  // Declared above createTraces, which reads pinnedCandids when it builds the
  // detection markers.
  const [cutoutPins, setCutoutPins] = useState<CutoutPin[]>([]);
  const pinnedCandids = useMemo(
    () => new Set(cutoutPins.map((pin) => pin.candid)),
    [cutoutPins],
  );
  // The alert this point came from where it carries one, else the
  // point's own id to look it up by. A point the broker served but
  // nobody saved has no id, so the candid is the only handle on it.
  const cutoutCustomdata = (points: any[]) =>
    points.map((point) => [
      point.altdata?.candid ?? null,
      point.id ?? null,
      point.mjd ?? null,
      point.filter ?? null,
    ]);
  // A pinned epoch is ringed, so a strip of cutouts can be read
  // back onto the points they came from.
  const pinnedOutline = (points: any[], color: string) => ({
    width: points.map((point) =>
      pinnedCandids.has(point.altdata?.candid) ? 3 : 1,
    ),
    color: points.map((point) =>
      pinnedCandids.has(point.altdata?.candid)
        ? muiTheme.palette.warning.main
        : color,
    ),
  });

  const createTraces = (
    groupedPhotometry: any,
    photometryStats: any,
    plotType: any,
    periodValue: any,
    periodUnitValue: any,
    smoothingValue: any,
    phaseValue: any,
    showNonDetectionsValue: any,
    showForcedPhotometryValue: any,
    showExtinctionCorrectionValue: any,
    showNegativeFluxValue: any,
    existingPlotData: any,
    filter2colorMapper: any,
  ): any => {
    const existingTracesVisibilities: any = {};
    if (existingPlotData && existingPlotData?.length > 0) {
      existingPlotData.forEach((trace: any) => {
        existingTracesVisibilities[trace.traceKey] = trace.visible;
      });
    }
    // one legend group per object; other objects get their id as a header
    const legendEntry = (key: string) => {
      const objId = groupedPhotometry[key][0].obj_id;
      const isOther = objId !== obj_id;
      return {
        name: isOther ? key.slice(objId.length + 1) : key,
        legendgroup: objId,
        // Plotly has no header offset, so indent with non-breaking spaces
        ...(isOther && {
          legendgrouptitle: { text: `\u00a0\u00a0${objId}` },
        }),
      };
    };
    // the page's own source first, then each other object
    const byObject = (a: string, b: string) =>
      Number(groupedPhotometry[a][0].obj_id !== obj_id) -
        Number(groupedPhotometry[b][0].obj_id !== obj_id) ||
      a.localeCompare(b, undefined, { numeric: true });
    if (plotType === "mag" || plotType === "flux") {
      const newPlotData = Object.keys(groupedPhotometry)
        .sort(byObject)
        .map((key) => {
          // Showing negative flux, anything with a measured flux is a
          // measurement with an uncertainty; only a point with no flux at all is
          // still an upper limit. Elsewhere a point is a detection if it has a
          // magnitude.
          const isMeasurement = (point: any) =>
            plotType === "flux" && showNegativeFluxValue
              ? point.measuredFlux !== null && point.measuredFlux !== undefined
              : point.mag !== null;
          const cadence = groupedPhotometry[key][0].origin;
          const greyed = isGreyed(cadence);
          // TEMPORARY: until we have a mapper for each sncosmo filter, we force the color to be black
          const colorRGB = greyed
            ? GREYED_RGB
            : filter2colorMapper[groupedPhotometry[key][0].filter] || [0, 0, 0];
          const fade = CADENCE_OPACITY[cadence] ?? 1;
          const colorBorder = rgba(colorRGB, fade);
          const colorInteriorNonDet = rgba(colorRGB, 0.1 * fade);
          const colorInteriorDet = rgba(colorRGB, 0.3 * fade);
          const colorError = rgba(colorRGB, 0.5 * fade);

          const existingDetectionTraceVisibility = existingPlotData
            ? existingTracesVisibilities[`${key}detections`]
            : true;
          const existingUpperLimitsTraceVisibility = existingPlotData
            ? existingTracesVisibilities[`${key}upperLimits`]
            : true;

          const radio =
            photometryStats?.hasRadio &&
            isRadioFilter(groupedPhotometry[key][0].filter);
          const onRadioPanel = radio && photometryStats.hasOptical;
          const inMag = plotType === "mag" && !radio;
          const showSignedFlux = plotType === "flux" && showNegativeFluxValue;
          const symlog =
            !onRadioPanel && isSymlogFlux(photometryStats, plotType);
          const { linthresh } = photometryStats.flux;
          const unitScale = inMag ? 1 : (FLUX_UNIT_FACTORS[fluxUnit] ?? 1);
          const textOf = (point: any) =>
            plotType === "mag" ? point.magText : point.text;
          const plottedPoints = binPhotometryInTime<any>(
            groupedPhotometry[key],
            timeBinMinutes,
            // Legend labels can merge distinct instruments or truncate origins.
            (point) =>
              JSON.stringify([
                point.obj_id,
                point.instrument_id ?? getPhotometryInstrumentLabel(point),
                point.filter,
                point.origin,
                point.magsys,
                point.altdata?.rfid,
              ]),
            (point) => {
              const forced = isForcedPhotometry(point.origin);
              if (
                forced &&
                Number.isFinite(point.measuredFlux) &&
                point.measuredFluxerr > 0
              ) {
                const extinctionScale = showExtinctionCorrectionValue
                  ? 10 ** (0.4 * (point.extinction ?? 0))
                  : 1;
                return {
                  flux: point.measuredFlux * extinctionScale * unitScale,
                  error: point.measuredFluxerr * extinctionScale * unitScale,
                };
              }
              if (!isMeasurement(point)) return { flux: NaN, error: NaN };
              if (inMag) {
                return magnitudeToFlux(
                  point.magDisplay ?? point.mag,
                  point.magerr,
                  PHOT_ZP,
                );
              }
              if (showExtinctionCorrectionValue && point.flux_corr != null) {
                // The API returns corrected flux on the stored AB scale.
                const zpScale =
                  10 ** (-0.4 * ((point.zp ?? PHOT_ZP) - PHOT_ZP));
                const extinctionScale = 10 ** (0.4 * point.extinction);
                return {
                  flux: point.fluxDisplay,
                  error:
                    (point.measuredFluxerr / zpScale) *
                    extinctionScale *
                    unitScale,
                };
              }
              return {
                flux: point.fluxDisplay ?? point.flux,
                error: point.fluxerr,
              };
            },
            (point, mjd, flux, error, count) => {
              const magnitude = binnedPhotometryMagnitude(
                flux,
                error,
                PHOT_ZP,
                showLowSignificance ? 0 : LOW_SIGNIFICANCE_SNR,
              );
              const isLimit = !showSignedFlux && !magnitude;
              const limitFlux = 5 * error;
              const limitingMag = fluxToMagnitude(
                limitFlux,
                error,
                PHOT_ZP,
              ).value;
              const label = inMag ? "Magnitude" : `Flux (${fluxUnit})`;
              const value = inMag ? magnitude?.value : flux;
              const uncertainty = inMag ? magnitude?.uncertainty : error;
              const limit = inMag ? limitingMag : limitFlux;
              const summary = isLimit
                ? `5σ upper limit (${label}): ${limit.toPrecision(5)}`
                : `${label}: ${value?.toPrecision(5)} ± ${uncertainty?.toPrecision(3)}`;
              const text = `MJD: ${mjd.toFixed(6)}<br>${count} measurements in a ${formatTimeBin(timeBinMinutes)} bin<br>${summary}`;
              return {
                ...point,
                id: null,
                altdata: null,
                mjd,
                sec_since_t0:
                  t0 && displayXAxisInlog ? daysToSec(mjd - t0) : undefined,
                measuredFlux: flux / unitScale,
                measuredFluxerr: error / unitScale,
                mag: magnitude?.value ?? null,
                magDisplay: magnitude?.value ?? null,
                fluxDisplay: isLimit ? limitFlux : flux,
                limiting_mag: limitingMag,
                magerr: magnitude?.uncertainty ?? null,
                fluxerr: error,
                text,
                magText: text,
              };
            },
          );
          const detections = plottedPoints.filter(isMeasurement);
          const upperLimits = plottedPoints.filter(
            (point) => !isMeasurement(point),
          );

          const detectionisFP =
            detections.length > 0 && isForcedPhotometry(detections[0].origin);

          const upperLimitisFP =
            upperLimits?.length > 0 &&
            isForcedPhotometry(upperLimits[0].origin);

          const limitValues = upperLimits.map((point: any) =>
            inMag ? point.limiting_mag : point.fluxDisplay,
          );
          const upperLimitsTrace: any = {
            dataType: "upperLimits",
            cadence,
            greyed,
            filter: groupedPhotometry[key][0].filter,
            isForcedPhotometry: upperLimitisFP,
            ...(!inMag &&
              !onRadioPanel && {
                fluxPoints: upperLimits.map((point) => toFluxPoint(point, 0)),
              }),
            customdata: cutoutCustomdata(upperLimits),
            x: upperLimits.map((point: any) =>
              t0 && displayXAxisInlog ? point.sec_since_t0 : point.mjd,
            ),
            y: symlog
              ? limitValues.map((value) => symlogForward(value, linthresh))
              : limitValues,
            ...(onRadioPanel && { yaxis: "y3" }),
            text: upperLimits.map(textOf),
            mode: "markers",
            type: "scatter",
            ...legendEntry(key),
            traceKey: `${key}upperLimits`,
            marker: {
              line: pinnedOutline(upperLimits, colorBorder),
              color: colorInteriorNonDet,
              opacity: 1,
              size: cadenceMarkerSize(cadence, markerSize),
              symbol: "triangle-down",
            },
            visible:
              showNonDetectionsValue === false ||
              showExtinctionCorrectionValue === true ||
              (upperLimitisFP === true && showForcedPhotometryValue === false)
                ? false
                : existingUpperLimitsTraceVisibility,
            hoverlabel: {
              bgcolor: muiTheme.palette.background.paper,
              font: { size: 14 },
              align: "left",
            },
            hovertemplate: "%{text}<extra></extra>",
          };

          const values = detections.map((point: any) =>
            inMag ? point.magDisplay : point.fluxDisplay,
          );
          const bars = detections.map((point: any) =>
            inMag ? point.magerr : point.fluxerr,
          );
          const { y, ...errorArrays } = symlog
            ? symlogErrorBars(values, bars, linthresh)
            : { y: values, array: bars };
          const detectionsTrace: any = {
            dataType: "detections",
            cadence,
            greyed,
            filter: groupedPhotometry[key][0].filter,
            isForcedPhotometry: detectionisFP,
            ...(!inMag &&
              !onRadioPanel && {
                fluxPoints: detections.map((point) =>
                  toFluxPoint(point, point.fluxerr),
                ),
              }),
            customdata: cutoutCustomdata(detections),
            x: detections.map((point: any) =>
              t0 && displayXAxisInlog ? point.sec_since_t0 : point.mjd,
            ),
            y,
            ...(onRadioPanel && { yaxis: "y3" }),
            error_y: {
              type: "data",
              ...errorArrays,
              visible: true,
              color: colorError,
              width: 1,
              thickness: 2,
            },
            text: detections.map(textOf),
            mode: "markers",
            type: "scatter",
            ...legendEntry(key),
            traceKey: `${key}detections`,
            marker: {
              line: pinnedOutline(detections, colorBorder),
              color: colorInteriorDet,
              size: cadenceMarkerSize(cadence, markerSize),
            },
            visible:
              detectionisFP === true && showForcedPhotometryValue === false
                ? false
                : existingDetectionTraceVisibility,
            hoverlabel: {
              bgcolor: muiTheme.palette.background.paper,
              font: { size: 14 },
              align: "left",
            },
            hovertemplate: "%{text}<extra></extra>",
          };

          const secondaryAxisX: any =
            t0 && displayXAxisInlog
              ? null
              : {
                  x: photometryStats.days_ago
                    ? [
                        photometryStats.days_ago.max,
                        photometryStats.days_ago.min,
                      ]
                    : [
                        photometryStats.sec_since_t0.min,
                        photometryStats.sec_since_t0.max,
                      ],
                  y: [photometryStats.mag.max, photometryStats.mag.min],
                  mode: "markers",
                  type: "scatter",
                  name: "secondaryAxisX",
                  legendgroup: "secondaryAxisX",
                  marker: {
                    line: {
                      width: 1,
                    },
                    opacity: 0,
                  },
                  visible: true,
                  showlegend: false,
                  xaxis: "x2",
                  hoverinfo: "skip",
                };

          const secondaryAxisY: any = {
            x: [photometryStats.mjd.min, photometryStats.mjd.max],
            mode: "markers",
            type: "scatter",
            name: "secondaryAxisY",
            legendgroup: "secondaryAxisY",
            marker: {
              line: {
                width: 1,
              },
              opacity: 0,
            },
            visible: true,
            showlegend: false,
            yaxis: "y2",
            hoverinfo: "skip",
          };
          if (inMag && dm && photometryStats) {
            secondaryAxisY.y = [
              photometryStats.mag.max - dm,
              photometryStats.mag.min - dm,
            ];
          }

          return [
            detectionsTrace,
            upperLimitsTrace,
            ...(secondaryAxisX ? [secondaryAxisX] : []),
            ...(photometryStats && inMag && dm ? [secondaryAxisY] : []),
          ];
        })
        .flat();

      const xrayYaxis =
        !photometryStats?.hasOptical && !photometryStats?.hasRadio ? "y" : "y4";
      const xrayPlotTraces = xrayResult.traces.map((trace: any) => {
        const isLimit = String(trace.name || "").includes("(upper limits)");
        const traceVis = existingTracesVisibilities[trace.name];
        return {
          ...trace,
          yaxis: xrayYaxis,
          filter: XRAY_FILTER_SENTINEL,
          dataType: isLimit ? "upperLimits" : "detections",
          visible: isLimit
            ? showNonDetectionsValue && !showExtinctionCorrectionValue
              ? (traceVis ?? true)
              : false
            : (traceVis ?? true),
        };
      });

      return greyedFirst(newPlotData).concat(xrayPlotTraces);
    }
    if (plotType === "period") {
      const newPlotData = Object.keys(groupedPhotometry)
        .filter(
          (key) =>
            !photometryStats?.hasOptical ||
            !isRadioFilter(groupedPhotometry[key][0].filter),
        )
        .sort(byObject)
        .map((key) => {
          // using the period state variable, calculate the phase of each point
          // and then plot the phase vs mag
          const cadence = groupedPhotometry[key][0].origin;
          const greyed = isGreyed(cadence);
          const colorRGB = greyed
            ? GREYED_RGB
            : filter2colorMapper[groupedPhotometry[key][0].filter] || [0, 0, 0];
          const fade = CADENCE_OPACITY[cadence] ?? 1;
          const colorBorder = rgba(colorRGB, fade);
          const colorInteriorNonDet = rgba(colorRGB, 0.1 * fade);
          const colorInteriorDet = rgba(colorRGB, 0.3 * fade);
          const colorError = rgba(colorRGB, 0.5 * fade);

          const scaledPeriodValue =
            periodValue / (periodUnitDividers[periodUnitValue] ?? 1);

          const phases = groupedPhotometry[key].map(
            (point: any) => (point.mjd % scaledPeriodValue) / scaledPeriodValue,
          );

          // split the y in det and non det
          let y = groupedPhotometry[key].map(
            (point: any) => point.magDisplay || point.limiting_mag,
          );
          let yerr = groupedPhotometry[key].map(
            (point: any) => point.magerr || null,
          );

          // reorder the points in y by increasing phase
          // to do so, we need to create an array of indices
          let indices = [];
          for (let i = 0; i < phases.length; i += 1) {
            indices.push(i);
          }
          indices = indices.sort((a, b) => phases[a] - phases[b]);
          y = indices.map((i) => y[i]);
          yerr = indices.map((i) => yerr[i]);
          const x = indices.map((i) => phases[i]);

          if (smoothingValue > 0) {
            y = smoothing_func(y, smoothingValue);
          }

          // split the points into detections and upper limits
          // to do so, use the indices and the groupedPhotometry[key] array to know which index corresponds to a detection or an upper limit
          let detectionsX = [];
          let detectionsY = [];
          let detectionsYerr = [];
          let detectionsPoints: any[] = [];
          let upperLimitsX = [];
          let upperLimitsY = [];
          let upperLimitsPoints: any[] = [];

          const groupForKey = groupedPhotometry[key] ?? [];
          for (let i = 0; i < indices.length; i += 1) {
            const idx = indices[i]!;
            const point = groupForKey[idx];
            if (point && point.mag !== null) {
              detectionsX.push(x[i]);
              detectionsY.push(y[i]);
              detectionsYerr.push(yerr[i]);
              detectionsPoints.push(point);
            } else if (point) {
              upperLimitsX.push(x[i]);
              upperLimitsY.push(y[i]);
              upperLimitsPoints.push(point);
            }
          }

          if (phaseValue === 2) {
            detectionsX = detectionsX.concat(detectionsX.map((p) => p + 1));
            detectionsY = detectionsY.concat(detectionsY);
            detectionsYerr = detectionsYerr.concat(detectionsYerr);
            detectionsPoints = detectionsPoints.concat(detectionsPoints);
            upperLimitsX = upperLimitsX.concat(upperLimitsX.map((p) => p + 1));
            upperLimitsY = upperLimitsY.concat(upperLimitsY);
            upperLimitsPoints = upperLimitsPoints.concat(upperLimitsPoints);
          }

          const existingDetectionTraceVisibility = existingPlotData
            ? existingTracesVisibilities[`${key}detections`]
            : true;

          const detectionsTrace: any = {
            dataType: "detections",
            cadence,
            greyed,
            filter: groupedPhotometry[key][0].filter,
            x: detectionsX,
            y: detectionsY,
            error_y: {
              type: "data",
              array: detectionsYerr,
              visible: true,
              color: colorError,
              width: 1,
              thickness: 2,
            },
            customdata: cutoutCustomdata(detectionsPoints),
            text: detectionsPoints.map((point) => point.magText),
            mode: "markers",
            type: "scatter",
            ...legendEntry(key),
            traceKey: `${key}detections`,
            marker: {
              line: pinnedOutline(detectionsPoints, colorBorder),
              color: colorInteriorDet,
              size: cadenceMarkerSize(cadence, markerSize),
            },
            visible: existingDetectionTraceVisibility,
            hoverlabel: {
              bgcolor: muiTheme.palette.background.paper,
              font: { size: 14 },
              align: "left",
            },
            hovertemplate: "%{text}<extra></extra>",
          };

          const existingUpperLimitsTraceVisibility = existingPlotData
            ? existingTracesVisibilities[`${key}upperLimits`]
            : true;

          const upperLimitsTrace: any = {
            dataType: "upperLimits",
            cadence,
            greyed,
            filter: groupedPhotometry[key][0].filter,
            x: upperLimitsX,
            y: upperLimitsY,
            customdata: cutoutCustomdata(upperLimitsPoints),
            text: upperLimitsPoints.map((point) => point.magText),
            mode: "markers",
            type: "scatter",
            ...legendEntry(key),
            traceKey: `${key}upperLimits`,
            marker: {
              line: pinnedOutline(upperLimitsPoints, colorBorder),
              color: colorInteriorNonDet,
              size: cadenceMarkerSize(cadence, markerSize),
              symbol: "triangle-down",
            },
            visible:
              showNonDetectionsValue === false ||
              showExtinctionCorrectionValue === true
                ? false
                : existingUpperLimitsTraceVisibility,
            hoverlabel: {
              bgcolor: muiTheme.palette.background.paper,
              font: { size: 14 },
              align: "left",
            },
            hovertemplate: "%{text}<extra></extra>",
          };

          let secondaryAxisY: any = {};
          if (dm && photometryStats) {
            secondaryAxisY = {
              x: [0, 1],
              y: [photometryStats.mag.max - dm, photometryStats.mag.min - dm],
              mode: "markers",
              type: "scatter",
              name: "secondaryAxisY",
              legendgroup: "secondaryAxisY",
              marker: {
                line: {
                  width: 1,
                },
                opacity: 0,
              },
              visible: true,
              showlegend: false,
              yaxis: "y2",
              hoverinfo: "skip",
            };
          }

          if (dm) {
            return [detectionsTrace, upperLimitsTrace, secondaryAxisY];
          }

          return [detectionsTrace, upperLimitsTrace];
        })
        .flat();

      return greyedFirst(newPlotData);
    }
    // A tab drawing its own plot has no traces, but callers still push onto this.
    return [];
  };

  // Widen the photometry ranges to the shown model fits, which can extend past
  // the data (a forecast lies entirely after it). The secondary x axis moves
  // with the MJD axis so the two stay aligned.
  const withModelFitRanges = (stats: any): any => {
    const ext = modelFitExtent(
      shownModelFits,
      extinctionByFilter,
      showExtinctionCorrection,
    );
    if (!stats || !ext) return stats;
    const [lo, hi] = stats.mjd.range;
    const dLo = Math.max(0, lo - (ext.mjd[0] - 1));
    const dHi = Math.max(0, ext.mjd[1] + 1 - hi);
    const faint = Math.min(ext.mag[1], stats.mag.max + MAX_FIT_MAG_BEYOND_DATA);
    const bright = Math.max(
      ext.mag[0],
      stats.mag.min - MAX_FIT_MAG_BEYOND_DATA,
    );
    const out = {
      ...stats,
      mjd: { ...stats.mjd, range: [lo - dLo, hi + dHi] },
      mag: {
        ...stats.mag,
        range: [
          Math.max(stats.mag.range[0], faint * 1.02),
          Math.min(stats.mag.range[1], bright * 0.98),
        ],
      },
    };
    if (stats.days_ago) {
      const [a, b] = stats.days_ago.range;
      out.days_ago = { ...stats.days_ago, range: [a + dLo, b - dHi] };
    } else if (stats.sec_since_t0) {
      const unit = displayXAxisInlog ? daysToSec(1) : 1;
      const [a, b] = stats.sec_since_t0.range;
      out.sec_since_t0 = {
        ...stats.sec_since_t0,
        range: [a - dLo * unit, b + dHi * unit],
      };
    }
    return out;
  };

  const createLayouts = (
    plotType: any,
    photStatsArg: any,
    dm_value: any,
    showExtinctionCorrectionValue: any,
    traces: any[],
  ): any => {
    const photStats_value =
      plotType === "mag" ? withModelFitRanges(photStatsArg) : photStatsArg;
    const radioOnly = photStats_value.hasRadio && !photStats_value.hasOptical;
    const xrayOnly =
      photStats_value.hasXray &&
      !photStats_value.hasOptical &&
      !photStats_value.hasRadio;
    const newLayouts: any = {};
    const magnitudeAxis =
      plotType === "period" || (plotType === "mag" && !radioOnly && !xrayOnly);
    const xrayAxisTitle = displayedXrayQuantity
      ? `${XRAY_QUANTITIES[displayedXrayQuantity].label} (${XRAY_QUANTITIES[displayedXrayQuantity].unit})`
      : "X-ray flux";
    const xrayLogAxis = displayFluxAxisInLog
      ? { type: "log", showexponent: "all", exponentformat: "power" }
      : { exponentformat: "e" };
    const axisStats = magnitudeAxis
      ? photStats_value.mag
      : photStats_value.flux;
    const range = [...axisStats.range];
    if (timeBinMinutes && plotType !== "period") {
      const binned = traces.filter(
        (trace) =>
          isPointTrace(trace) &&
          !["y3", "y4"].includes(trace.yaxis) &&
          trace.visible !== false,
      );
      if (magnitudeAxis) {
        for (const trace of binned) {
          trace.y.forEach((value: number, index: number) => {
            if (!Number.isFinite(value)) return;
            const error = trace.error_y?.array[index] ?? 0;
            range[0] = Math.max(range[0], value + error + 0.1);
            range[1] = Math.min(range[1], value - error - 0.1);
          });
        }
      } else {
        const binnedExtent = fluxExtent(
          binned.flatMap((trace) => trace.fluxPoints ?? []),
        );
        if (binnedExtent) {
          range[0] = Math.min(range[0], binnedExtent[0]);
          range[1] = Math.max(range[1], binnedExtent[1]);
        }
      }
    }
    if (plotType === "mag" || plotType === "flux") {
      if (t0 && displayXAxisInlog) {
        newLayouts.xaxis = {
          title: {
            text: "T - T0 (s)",
          },
          side: "bottom",
          range: photStats_value.sec_since_t0.range.map(Math.log10),
          type: "log",
          showexponent: "all",
          exponentformat: "power",
          zeroline: false,
          ...BASE_LAYOUT,
          ...axisTheme,
        };
      } else {
        newLayouts.xaxis = {
          title: {
            text: "MJD",
          },
          side: "top",
          range: [...photStats_value.mjd.range],
          tickformat: ".6~f",
          zeroline: false,
          ...BASE_LAYOUT,
          ...axisTheme,
        };
        // Otherwise Plotly syncs an overlaid axis to the MJD ticks.
        const dayTicks = {
          tickmode: "auto",
          tickformat: ",.0f",
          tickformatstops: [
            { dtickrange: [null, 0.1], value: ",.2f" },
            { dtickrange: [0.1, 1], value: ",.1f" },
            { dtickrange: [1, null], value: ",.0f" },
          ],
        };
        newLayouts.xaxis2 = photStats_value.days_ago
          ? {
              title: {
                text: "Days Ago",
              },
              range: [...photStats_value.days_ago.range],
              overlaying: "x",
              side: "bottom",
              showgrid: false,
              zeroline: false,
              ...dayTicks,
              ...BASE_LAYOUT,
              ...axisTheme,
            }
          : {
              title: {
                text: "T - T0 (days)",
              },
              range: [...photStats_value.sec_since_t0.range],
              overlaying: "x",
              side: "bottom",
              showgrid: false,
              zeroline: false,
              ...dayTicks,
              ...BASE_LAYOUT,
              ...axisTheme,
            };
      }
    } else if (plotType === "period") {
      newLayouts.xaxis = {
        title: {
          text: "Phase",
        },
        side: "bottom",
        range: [0, phase],
        tickformat: ".2f",
        ...BASE_LAYOUT,
        ...axisTheme,
      };
    }

    if (magnitudeAxis) {
      const magLabel = showExtinctionCorrectionValue
        ? magsys.toUpperCase().concat(" Mag (Extinction-Corrected)")
        : magsys.toUpperCase().concat(" Mag");
      newLayouts.yaxis = {
        title: {
          text: magLabel,
        },
        range,
        zeroline: false,
        ...BASE_LAYOUT,
        ...axisTheme,
      };
      if (dm && photStats_value) {
        newLayouts.yaxis2 = {
          title: {
            text: "m - DM",
          },
          range: [range[0] - dm_value, range[1] - dm_value],
          overlaying: "y",
          side: "right",
          showgrid: false,
          zeroline: false,
          // Ticks come from the mag axis, so a fractional DM leaves every label fractional.
          tickformat: ".1f",
          tickformatstops: [
            { dtickrange: [null, 0.1], value: ".2f" },
            { dtickrange: [0.1, null], value: ".1f" },
          ],
          ...BASE_LAYOUT,
          ...axisTheme,
        };
      }
    } else if (xrayOnly && (plotType === "flux" || plotType === "mag")) {
      newLayouts.yaxis = {
        title: {
          text: xrayAxisTitle,
        },
        autorange: true,
        zeroline: false,
        ...xrayLogAxis,
        ...BASE_LAYOUT,
        ...axisTheme,
      };
    } else if (plotType === "flux" || plotType === "mag") {
      const fluxLabel = radioOnly
        ? `Flux density (${fluxUnit})`
        : `${
            showExtinctionCorrectionValue
              ? "Flux (Extinction-Corrected)"
              : "Flux"
          } (${fluxUnit})`;
      if (isSymlogFlux(photStats_value, plotType)) {
        newLayouts.yaxis = {
          title: {
            text: fluxLabel,
          },
          range: computeSymlogRange(range[0], range[1], axisStats.linthresh),
          type: "linear",
          ...BASE_LAYOUT,
          ...axisTheme,
          tickmode: "array",
          zerolinewidth: 1.5,
          minor: { showgrid: false, ticks: "" },
        };
      } else if (displayFluxAxisInLog) {
        const [fluxMin, fluxMax] = range;
        // A log axis can't show non-positive flux, so clamp the lower bound.
        const lo = fluxMin > 0 ? fluxMin : fluxMax / 1e4;
        newLayouts.yaxis = {
          title: {
            text: fluxLabel,
          },
          range: [Math.log10(lo), Math.log10(fluxMax)],
          type: "log",
          showexponent: "all",
          exponentformat: "power",
          ...BASE_LAYOUT,
          ...axisTheme,
        };
      } else {
        newLayouts.yaxis = {
          title: {
            text: fluxLabel,
          },
          range: radioOnly
            ? [
                Math.min(0, timeBinMinutes ? range[0] : axisStats.min),
                Math.max(axisStats.max * 1.1, timeBinMinutes ? range[1] : 0),
              ]
            : range,
          ...BASE_LAYOUT,
          ...axisTheme,
        };
      }
    }

    if (plotType === "mag" || plotType === "flux") {
      const hasOptical = Boolean(photStats_value.hasOptical);
      const hasRadio = Boolean(photStats_value.hasRadio);
      const hasXray = Boolean(photStats_value.hasXray);
      const bottomAxis = newLayouts.xaxis2 ? "xaxis2" : "xaxis";

      if (hasOptical && hasRadio && hasXray) {
        newLayouts.yaxis.domain = THREE_PANEL_OPTICAL_DOMAIN;
        newLayouts.yaxis3 = {
          title: {
            text: `Flux density (${fluxUnit})`,
          },
          domain: THREE_PANEL_RADIO_DOMAIN,
          anchor: "x",
          autorange: true,
          zeroline: false,
          ...(displayFluxAxisInLog && {
            type: "log",
            showexponent: "all",
            exponentformat: "power",
          }),
          ...BASE_LAYOUT,
          ...axisTheme,
        };
        newLayouts.yaxis4 = {
          title: {
            text: xrayAxisTitle,
          },
          domain: THREE_PANEL_XRAY_DOMAIN,
          anchor: "x",
          autorange: true,
          zeroline: false,
          ...xrayLogAxis,
          ...BASE_LAYOUT,
          ...axisTheme,
        };
        newLayouts[bottomAxis].anchor = "y4";
      } else if (hasOptical && hasRadio) {
        newLayouts.yaxis.domain = OPTICAL_PANEL_DOMAIN;
        newLayouts.yaxis3 = {
          title: {
            text: `Flux density (${fluxUnit})`,
          },
          domain: RADIO_PANEL_DOMAIN,
          anchor: "x",
          autorange: true,
          zeroline: false,
          ...(displayFluxAxisInLog && {
            type: "log",
            showexponent: "all",
            exponentformat: "power",
          }),
          ...BASE_LAYOUT,
          ...axisTheme,
        };
        newLayouts[bottomAxis].anchor = "y3";
      } else if (hasXray && (hasOptical || hasRadio)) {
        newLayouts.yaxis.domain = OPTICAL_PANEL_DOMAIN;
        newLayouts.yaxis4 = {
          title: {
            text: xrayAxisTitle,
          },
          domain: RADIO_PANEL_DOMAIN,
          anchor: "x",
          autorange: true,
          zeroline: false,
          ...xrayLogAxis,
          ...BASE_LAYOUT,
          ...axisTheme,
        };
        newLayouts[bottomAxis].anchor = "y4";
      }
    }
    return newLayouts;
  };

  useEffect(() => {
    // Not a lazy query: it keeps only its last subscription.
    const subscriptions = selectedDuplicates.map((dup) =>
      dispatch(
        photometryApi.endpoints.fetchSourcePhotometry.initiate({
          id: dup,
          params: photometryParams,
        }),
      ),
    );
    return () => subscriptions.forEach((s) => s.unsubscribe());
  }, [dispatch, selectedDuplicates, photometryParams]);

  useEffect(() => {
    if (profile?.id && defaultVisibleFilters === null) {
      setDefaultVisibleFilters(
        (profile as any)?.preferences?.automaticallyVisibleFilters || [],
      );
    }
  }, [profile]);

  const cutoutCount = useMemo(
    () =>
      [obj_id, ...(selectedDuplicates || [])]
        .flatMap((id) => photometry?.[id] || [])
        .filter((point: any) => point.altdata?.candid).length,
    [photometry, obj_id, selectedDuplicates],
  );

  useEffect(() => {
    if (
      (photometry || xrayDatasets.length > 0) &&
      selectedDuplicates &&
      filter2color &&
      defaultVisibleFilters
    ) {
      const objPhotometry = photometry?.[obj_id] ?? [];
      if (!objPhotometry.length && xrayDatasets.length === 0) {
        return;
      }
      const duplicatesPhotometry = selectedDuplicates
        .map((duplicate) => photometry[duplicate] || [])
        .flat();

      // Filter out SwiftXRT points as they are not relevant for in the vega system
      const allPhotometry = [...objPhotometry, ...duplicatesPhotometry];
      let photometryFiltered = allPhotometry.filter(
        (point) => !(point.filter === "swiftxrt" && magsys === "vega"),
      );

      if (showOnlyValidated) {
        photometryFiltered = photometryFiltered.filter(
          (point) =>
            point.validations &&
            point.validations.length > 0 &&
            point.validations[0]?.validated === true,
        );
      }

      if (showOnlyWithCutouts && cutoutCount > 0) {
        photometryFiltered = photometryFiltered.filter(
          (point) => point.altdata?.candid,
        );
      }

      const [newPhotometry, newPhotStats] = preparePhotometry(
        photometryFiltered,
        dm,
        showExtinctionCorrection,
        showLowSignificance,
        showNegativeFlux,
      );
      const groupedPhotometry = groupPhotometry(newPhotometry);
      setPhotStats(newPhotStats);
      setData(groupedPhotometry);

      const traces = createTraces(
        groupedPhotometry,
        newPhotStats,
        tabToPlotType(tabIndex),
        period,
        periodUnit,
        smoothing,
        phase,
        showNonDetections,
        showForcedPhotometry,
        showExtinctionCorrection,
        showNegativeFlux,
        plotData || [],
        filter2color,
      );

      // Overlay analysis-service model fits (e.g. NMMA) on the photometry. The
      // x transform matches the detections trace (MJD, or sec-since-t0 in log).
      traces.push(
        ...buildModelLightcurveTraces(
          shownModelFits,
          filter2color,
          (mjd: number) =>
            t0 && displayXAxisInlog ? daysToSec(mjd - t0) : mjd,
          tabToPlotType(tabIndex),
          extinctionByFilter,
          showExtinctionCorrection,
        ),
      );

      if (defaultVisibleFilters?.length > 0 && !appliedDefaultVisibleFilters) {
        const visibleTraces = traces.map((trace: any) => {
          const newTrace = { ...trace };
          if (!(
            newTrace.name &&
            ["detections", "upperLimits"].includes(newTrace.dataType)
          )) {
            return newTrace;
          }
          if (
            defaultVisibleFilters.some((filter: any) =>
              newTrace.name.includes(filter),
            )
          ) {
            newTrace.visible = true;
          } else {
            newTrace.visible = "legendonly";
          }
          return newTrace;
        });
        setPlotData(visibleTraces);
        setAppliedDefaultVisibleFilters(true);
      } else {
        setPlotData(traces);
      }

      const newLayouts = createLayouts(
        tabToPlotType(tabIndex),
        newPhotStats,
        dm,
        showExtinctionCorrection,
        traces,
      );
      setLayouts((current: any) =>
        userZoomed.current
          ? keepDeclaredRanges(newLayouts, current)
          : newLayouts,
      );
      setInitialized(true);
    }
  }, [
    photometry,
    selectedDuplicates,
    defaultVisibleFilters,
    filter2color,
    dm,
    t0,
    displayXAxisSinceT0,
    displayXAxisInlog,
    displayFluxAxisInLog,
    fluxUnit,
    showOnlyValidated,
    showOnlyWithCutouts,
    cutoutCount,
    timeBinMinutes,
    shownModelFits,
    showLowSignificance,
    showNegativeFlux,
    showExtinctionCorrection,
    // Pinning rings a marker, which is part of the traces.
    pinnedCandids,
    xrayDatasets,
    displayedXrayQuantity,
  ]);

  // Only an axis whose meaning changed invalidates the user's zoom. New or
  // refetched points reuse the revision, so Plotly keeps the current view.
  useEffect(() => {
    if (initialized) {
      userZoomed.current = false;
      setLayoutRevision((revision) => revision + 1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    displayXAxisSinceT0,
    displayXAxisInlog,
    displayFluxAxisInLog,
    showNegativeFlux && displayFluxAxisInLog,
    fluxUnit,
    dm,
    t0,
    tabIndex,
    phase,
    displayedXrayQuantity,
  ]);

  // The main object's photometry (including extinction toggle and magsys) is
  // fetched declaratively via useFetchSourcePhotometryQuery above.

  useEffect(() => {
    // The SED and Solar System tabs draw their own plots: nothing to rebuild.
    if (initialized && filter2color && tabToPlotType(tabIndex)) {
      const traces = createTraces(
        data,
        photStats,
        tabToPlotType(tabIndex),
        period,
        periodUnit,
        smoothing,
        phase,
        showNonDetections,
        showForcedPhotometry,
        showExtinctionCorrection,
        showNegativeFlux,
        plotData,
        filter2color,
      );
      traces.push(
        ...buildModelLightcurveTraces(
          shownModelFits,
          filter2color,
          (mjd: number) =>
            t0 && displayXAxisInlog ? daysToSec(mjd - t0) : mjd,
          tabToPlotType(tabIndex),
          extinctionByFilter,
          showExtinctionCorrection,
        ),
      );
      setPlotData(traces);
      const newLayouts = createLayouts(
        tabToPlotType(tabIndex),
        photStats,
        dm,
        showExtinctionCorrection,
        traces,
      );
      setLayouts(newLayouts);
    }
  }, [tabIndex, phase, shownModelFits, selectedCadence]);

  useEffect(() => {
    if (initialized && filter2color && layoutReset) {
      const plotType = tabToPlotType(tabIndex);
      const points = (plotData || []).filter(
        (trace: any) => isPointTrace(trace) && trace.x.length > 0,
      );
      const shown = points.filter(isTraceShown);
      // With some points hidden, fit the ones left on screen.
      const fitShown = shown.length > 0 && !points.every(isTraceShown);
      const newLayouts = createLayouts(
        plotType,
        fitShown
          ? statsForTraces(photStats, shown, {
              logX: Boolean(t0 && displayXAxisInlog),
              isPhase: plotType === "period",
            })
          : photStats,
        dm,
        showExtinctionCorrection,
        fitShown ? shown : plotData || [],
      );
      setLayouts(newLayouts);
      setLayoutRevision((revision) => revision + 1);
      // Redraws (new points, a pinned cutout) must not widen a fitted view.
      userZoomed.current = fitShown;
      if (shown.length === 0) {
        // Nothing left to fit: bring back the entries hidden from the legend
        // or the band chips; those hidden by a display setting stay hidden.
        setPlotData((traces: any) =>
          (traces || []).map((trace: any) =>
            isPointTrace(trace) && trace.visible === "legendonly"
              ? { ...trace, visible: true }
              : trace,
          ),
        );
      }
      setLayoutReset(false);
    }
  }, [layoutReset]);

  useEffect(() => {
    if (initialized && filter2color && tabIndex === 2) {
      const traces = createTraces(
        data,
        photStats,
        tabToPlotType(tabIndex),
        period,
        periodUnit,
        smoothing,
        phase,
        showNonDetections,
        showForcedPhotometry,
        showExtinctionCorrection,
        showNegativeFlux,
        plotData,
        filter2color,
      );
      setPlotData(traces);
    }
  }, [period, periodUnit, smoothing]);

  useEffect(() => {
    if (initialized && annotations !== null) {
      const annotationPeriod = findAnnotationPeriod(
        annotations,
        enumTypes?.["ALLOWED_BANDPASSES"],
      );
      if (annotationPeriod !== null) {
        setPeriod(annotationPeriod);
      }
    }
  }, [initialized && annotations, enumTypes]);

  useEffect(() => {
    const newMarkerSize = parseInt(markerSize, 10);
    if (Number.isNaN(newMarkerSize)) {
      return;
    }
    setPlotData((current: any) => {
      if (!current) {
        return current;
      }
      return current.map((trace: any) => {
        if (!trace.marker) {
          return trace;
        }
        return {
          ...trace,
          marker: {
            ...trace.marker,
            size: cadenceMarkerSize(trace.cadence, newMarkerSize),
          },
        };
      });
    });
  }, [markerSize]);

  useEffect(() => {
    setPlotData((current: any) => {
      if (!current) {
        return current;
      }
      return current.map((trace: any) => {
        const newTrace = { ...trace };

        if (
          newTrace.dataType === "upperLimits" &&
          newTrace.isForcedPhotometry
        ) {
          newTrace.visible =
            showForcedPhotometry &&
            showNonDetections &&
            !showExtinctionCorrection;
          newTrace.showlegend =
            showForcedPhotometry &&
            showNonDetections &&
            !showExtinctionCorrection;
        } else if (newTrace.dataType === "upperLimits") {
          newTrace.visible = showNonDetections && !showExtinctionCorrection;
          newTrace.showlegend = showNonDetections && !showExtinctionCorrection;
        }

        return newTrace;
      });
    });
  }, [showNonDetections, showExtinctionCorrection]);

  useEffect(() => {
    if (plotData) {
      const newPlotData = plotData.map((trace: any) => {
        const newTrace = { ...trace };

        if (
          newTrace.dataType === "upperLimits" &&
          newTrace.isForcedPhotometry
        ) {
          newTrace.visible = showForcedPhotometry && showNonDetections;
          newTrace.showlegend = showForcedPhotometry && showNonDetections;
        } else if (newTrace.isForcedPhotometry) {
          newTrace.visible = showForcedPhotometry;
          newTrace.showlegend = showForcedPhotometry;
        }

        return newTrace;
      });

      setPlotData(newPlotData);
    }
  }, [showForcedPhotometry]);

  const handleChangeTab = (_event: any, newValue: number) => {
    setTabIndex(newValue);
  };

  // Spectra on this source that the viewer cannot open: marked like the others,
  // in a colour that says so, and clickable to ask the owner for them.
  const { data: dataAvailability } = useGetDataAvailabilityQuery(obj_id, {
    skip: !obj_id,
  });
  const unsharedSpectra = dataAvailability?.spectra ?? [];
  const [spectrumToRequest, setSpectrumToRequest] =
    useState<SpectrumAvailability | null>(null);

  const yMarkers: any[] = [];
  if (photStats) {
    const markerStats =
      tabToPlotType(tabIndex) === "mag"
        ? withModelFitRanges(photStats)
        : photStats;
    const radioOnly = photStats.hasRadio && !photStats.hasOptical;
    yMarkers.push(
      tabToPlotType(tabIndex) === "period" ||
        (tabToPlotType(tabIndex) === "mag" && !radioOnly)
        ? markerStats.mag.range[1]
        : isSymlogFlux(photStats, tabToPlotType(tabIndex))
          ? symlogForward(markerStats.flux.range[1], markerStats.flux.linthresh)
          : markerStats.flux.range[1],
    );
  }

  const logTimeX = Boolean(t0 && displayXAxisInlog);
  const eventMarkerX = (mjd: number | null | undefined): number | null => {
    if (mjd == null || !Number.isFinite(mjd)) return null;
    const x = logTimeX ? daysToSec(mjd - t0!) : mjd;
    return !logTimeX || x > 0 ? x : null;
  };

  const eventMarkers: any[] =
    photStats && tabIndex !== 2
      ? spectra
          .flatMap((spectrum: any) => {
            const x = eventMarkerX(spectrum.observed_at_mjd);
            if (x === null) return [];
            const hovertext = `<br>Observed at (UTC): ${spectrum.observed_at}
    <br>Observed at (MJD): ${spectrum.observed_at_mjd.toFixed(6)}
    <br>Instrument: ${spectrum.instrument_name}
    <br>Telescope: ${spectrum.telescope_name}
    <br>PI: ${spectrum.pi || ""}
    <br>Origin: ${spectrum.origin || ""}
    <extra></extra>
    `;
            return [
              {
                x: [x],
                y: yMarkers,
                mode: "text",
                type: "scatter",
                name: "Spectrum",
                legendgroup: "Spectrum",
                text: ["S"],
                textposition: "bottom center",
                textfont: { color: muiTheme.palette.text.primary, size: 16 },
                marker: {
                  line: {
                    width: 1,
                  },
                  opacity: 1,
                },
                visible: true,
                showlegend: false,
                hoverlabel: {
                  bgcolor: muiTheme.palette.background.paper,
                  font: { size: 14 },
                  align: "left",
                },
                hovertemplate: hovertext,
              },
            ];
          })
          .concat(
            (gcn_events || []).flatMap((event: any) => {
              const x = eventMarkerX(event.dateobs_mjd);
              if (x === null) return [];
              const hovertext = `<br>Dateobs: ${event.dateobs}
    <br>Aliases: ${(event.aliases || []).join(", ")}
    <extra></extra>
    `;
              return [
                {
                  x: [x],
                  y: yMarkers,
                  mode: "text",
                  type: "scatter",
                  name: "GCN Event",
                  legendgroup: "GCN Event",
                  text: ["G"],
                  textposition: "bottom center",
                  textfont: { color: muiTheme.palette.text.primary, size: 16 },
                  marker: {
                    line: {
                      width: 1,
                    },
                    opacity: 1,
                  },
                  visible: true,
                  showlegend: false,
                  hoverlabel: {
                    bgcolor: muiTheme.palette.background.paper,
                    font: { size: 14 },
                    align: "left",
                  },
                  hovertemplate: hovertext,
                },
              ];
            }),
          )
          .concat(
            unsharedSpectrumTraces(
              unsharedSpectra,
              yMarkers,
              {
                available: muiTheme.palette.warning.main,
                requested: muiTheme.palette.text.disabled,
              },
              muiTheme.palette.background.paper,
            ).flatMap((trace) => {
              const x = eventMarkerX(trace.x[0]);
              return x === null ? [] : [{ ...trace, x: [x] }];
            }),
          )
      : [];

  const hasAnyTimeSeries = hasOpticalPhotometry || xrayDatasets.length > 0;
  const showControls = !guided || showGuidedControls;
  const showModelFits =
    tabIndex === 0 && !guided && (effectiveModelFits.length > 0 || !isReadOnly);
  const needsOpticalForTab =
    !hasOpticalPhotometry && (tabIndex === 2 || isSedTab || isSolarSystemTab);
  const opticalReady = Boolean(
    (photometry || xrayDatasets.length > 0) && config && photStats,
  );
  if (!needsOpticalForTab && hasAnyTimeSeries && !opticalReady) {
    return (
      <PhotometryPlotSkeleton
        height={plotStyle?.height || "70vh"}
        showRunFit={!isReadOnly && !guided}
        showDuplicates={duplicateOptions?.length > 0}
      />
    );
  }

  // Traces hidden outright (visible: false) are off by a display setting
  // (non-detections, forced photometry), not by the user's legend choice.
  const bandGroups: Record<string, any[]> = {};
  (plotData || []).forEach((trace: any) => {
    if (
      ["detections", "upperLimits"].includes(trace.dataType) &&
      trace.visible !== false
    ) {
      (bandGroups[bandGroup(trace.filter)] ??= []).push(trace);
    }
  });
  const showBands =
    !needsOpticalForTab &&
    isLightCurveTab &&
    (Object.keys(bandGroups).length > 1 || cutoutCount > 0);
  const toggleBandGroup = (traces: any[]) => {
    const visible = traces.some(isTraceShown) ? "legendonly" : true;
    setPlotData(
      plotData.map((trace: any) =>
        traces.includes(trace) ? { ...trace, visible } : trace,
      ),
    );
  };
  // Like a legend double click: show only this group, or show all groups if
  // it is already the only one shown. Ignores the group's own state, which
  // the first click of the double click has just toggled.
  const isolateBandGroup = (traces: any[]) => {
    const others = Object.values(bandGroups)
      .flat()
      .filter((trace: any) => !traces.includes(trace));
    const showAll = !others.some(isTraceShown);
    setPlotData(
      plotData.map((trace: any) => {
        if (traces.includes(trace)) return { ...trace, visible: true };
        if (others.includes(trace))
          return { ...trace, visible: showAll ? true : "legendonly" };
        return trace;
      }),
    );
  };

  const mobileLegendEntries = (plotData || []).filter(
    (trace: any) => trace.showlegend !== false,
  ).length;

  const symlogRange =
    fluxZoom?.revision === layoutRevision
      ? fluxZoom.range
      : layouts.yaxis?.range;
  const symlogTicks =
    symlogRange && isSymlogFlux(photStats, tabToPlotType(tabIndex))
      ? buildSymlogTicks(
          symlogRange[0],
          symlogRange[1],
          photStats.flux.linthresh,
        )
      : null;

  return (
    <div style={{ width: "100%", height: "100%" }} id="photometry-plot">
      <Tabs
        value={tabIndex}
        onChange={handleChangeTab}
        aria-label="gcn_tabs"
        variant="scrollable"
        {...({ xs: 12 } as any)}
        sx={{
          display: {
            maxWidth: "95vw",
            width: "100%",
            "& > button": { lineHeight: "1.5rem" },
          },
        }}
      >
        <Tab value={0} label="Mag" />
        <Tab value={1} label="Flux" />
        <Tab value={2} label="Period" />
        {showSed && <Tab value={3} label="SED" />}
        {is_roid && <Tab value={4} label="Solar System" />}
      </Tabs>

      {needsOpticalForTab && (
        <Box sx={{ px: 2, py: 3 }}>
          <EmptyText>No optical or radio photometry yet.</EmptyText>
        </Box>
      )}
      {hasOpticalPhotometry && isSolarSystemTab && (
        <SolarSystemPlot ctrl={solarSystemCtrl} />
      )}
      {hasOpticalPhotometry && isSedTab && (
        <SEDPlot
          obj_id={obj_id}
          measurements={sedMeasurements}
          fluxUnit={fluxUnit}
          onFluxUnitChange={setFluxUnit}
          showExtinctionCorrection={showExtinctionCorrection}
          markerSize={markerSize}
          onMarkerSizeChange={setMarkerSize}
          rowClassName={classes.controlRow}
          labelClassName={classes.controlLabel}
          height={plotStyle?.height}
          mode={mode}
        />
      )}
      {showBands && (
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 1,
            px: 2,
            pt: 1.5,
          }}
        >
          <Typography className={classes.controlLabel} sx={{ mr: 0.5 }}>
            Bands
          </Typography>
          {Object.entries(bandGroups)
            .sort(
              ([a], [b]) =>
                BAND_GROUP_ORDER.indexOf(a) - BAND_GROUP_ORDER.indexOf(b),
            )
            .map(([group, traces]) => {
              const shown = traces.some(isTraceShown);
              const colors = [
                ...new Set(
                  traces.map((trace: any) =>
                    trace.filter === XRAY_FILTER_SENTINEL &&
                    typeof trace.marker?.color === "string"
                      ? trace.marker.color
                      : rgba(filter2color?.[trace.filter] || [0, 0, 0], 1),
                  ),
                ),
              ];
              return (
                <SeriesChip
                  key={group}
                  label={group}
                  swatches={colors.map((color) => ({ color }))}
                  shown={shown}
                  tooltip="Double-click to show only this band"
                  onToggle={() => toggleBandGroup(traces)}
                  onIsolate={() => isolateBandGroup(traces)}
                />
              );
            })}
          {cutoutCount > 0 && (
            <Chip
              size="small"
              variant="outlined"
              color={showOnlyWithCutouts ? "primary" : "default"}
              aria-pressed={showOnlyWithCutouts}
              label={
                <>
                  Points with cutouts <strong>{cutoutCount}</strong>
                </>
              }
              onClick={() => setShowOnlyWithCutouts(!showOnlyWithCutouts)}
              sx={(theme) => ({
                height: 28,
                ml: { sm: "auto" },
                fontSize: "0.875rem",
                "& .MuiChip-label": { px: 1.25 },
                ...(showOnlyWithCutouts
                  ? { bgcolor: alpha(theme.palette.primary.main, 0.12) }
                  : { borderColor: "divider" }),
              })}
            />
          )}
        </Box>
      )}

      <div
        style={{
          width: "100%",
          height:
            mode === "desktop"
              ? plotStyle?.height || "70vh"
              : `calc(${plotStyle?.height || "70vh"} + ${mobileLegendEntries * 1.5}rem)`,
          overflowX: "scroll",
          display: !needsOpticalForTab && isLightCurveTab ? undefined : "none",
        }}
      >
        <Plot
          data={(plotData || []).concat(eventMarkers || [])}
          layout={{
            ...layouts,
            ...(symlogTicks && {
              yaxis: { ...layouts.yaxis, ...symlogTicks },
            }),
            ...plotCanvasTheme(muiTheme),
            uirevision: layoutRevision,
            legend: {
              orientation: mode === "desktop" ? "v" : "h",
              yanchor: "top",
              // on mobile with a lot of legend entries, we need to move the legend down to avoid overlap
              y: mode === "desktop" ? 1 : plotData?.length > 10 ? -0.4 : -0.3,
              x: mode === "desktop" ? (dm ? 1.15 : 1) : 0,
              font: { size: 14 },
              groupclick: "toggleitem",
              tracegroupgap: 8,
            },
            showlegend: true,
            autosize: true,
            margin: {
              l: 70,
              r: 30,
              b: 75,
              t: 80,
              pad: 0,
            },
            shapes: [
              layouts.yaxis?.domain ?? [0, 1],
              ...(layouts.yaxis3?.domain ? [layouts.yaxis3.domain] : []),
              ...(layouts.yaxis4?.domain ? [layouts.yaxis4.domain] : []),
            ].map(([y0, y1]: number[]) => ({
              type: "rect",
              xref: "paper",
              yref: "paper",
              x0: 0,
              y0,
              x1: 1,
              y1,
              line: {
                color: muiTheme.palette.text.secondary,
                width: 1,
              },
            })),
          }}
          config={plotConfig}
          useResizeHandler
          onRelayout={(event: any) => {
            const keys = Object.keys(event || {});
            if (keys.some((key) => key.includes(".range"))) {
              userZoomed.current = true;
            }
            if (event?.["yaxis.range[0]"] != null) {
              setFluxZoom({
                revision: layoutRevision,
                range: [event["yaxis.range[0]"], event["yaxis.range[1]"]],
              });
            }
            if (keys.some((key) => key.endsWith(".autorange"))) {
              userZoomed.current = false;
            }
          }}
          onClick={(event: any) => {
            const points = event?.points || [];
            const spectrumPoint = points.find(
              (p: any) => p?.data?.name === UNSHARED_SPECTRUM,
            );
            if (spectrumPoint) {
              const spectrumId = Array.isArray(spectrumPoint.customdata)
                ? spectrumPoint.customdata[0]
                : spectrumPoint.customdata;
              setSpectrumToRequest(
                unsharedSpectra.find(
                  (spectrum) => spectrum.id === spectrumId,
                ) as SpectrumAvailability,
              );
              return;
            }
            // Armed only on points that carry an alert, matching the tooltip.
            const alertPoint = points.find(
              (p: any) =>
                ["detections", "upperLimits"].includes(p?.data?.dataType) &&
                p?.customdata?.[0] != null,
            );
            if (alertPoint) {
              const [candid, photometryId, mjd, filter] = alertPoint.customdata;
              // Clicking a pinned epoch again removes it, so the same click
              // both adds and takes away.
              setCutoutPins((pins) =>
                pins.some((pin) => pin.candid === candid)
                  ? pins.filter((pin) => pin.candid !== candid)
                  : [...pins, { candid, photometryId, mjd, filter }],
              );
            }
          }}
          onDoubleClick={() => setLayoutReset(true)}
          onRestyle={() => setLegendRevision((n) => n + 1)}
          onLegendDoubleClick={(e: any) => {
            // e contains a curveNumber (index of the trace clicked in the legend)
            /// and a data object (plotting data)
            // we customize the legend double click behavior
            const visibleTraces = e.data.filter(
              (trace: any) =>
                ["detections", "upperLimits"].includes(trace.dataType) &&
                (trace.visible === true || trace.visible === undefined),
            ).length;
            const visibleTraceIndex = e.data.findIndex(
              (trace: any) =>
                ["detections", "upperLimits"].includes(trace.dataType) &&
                (trace.visible === true || trace.visible === undefined),
            );
            e.data.forEach((trace: any, index: number) => {
              if (
                [
                  "secondaryAxisX",
                  "secondaryAxisY",
                  "Spectrum",
                  "GCN Event",
                ].includes(trace.name) ||
                index === e.curveNumber
              ) {
                // if its a marker, secondary axis, or the trace that was double clicked, it's always visible
                trace.visible = true;
              } else if (!showForcedPhotometry && trace.isForcedPhotometry) {
                trace.visible = false;
              } else if (
                !showNonDetections &&
                trace.dataType === "upperLimits"
              ) {
                // if we don't want to show non detections, hide them
                trace.visible = false;
              } else if (
                (visibleTraces === 1 && e.curveNumber === visibleTraceIndex) ||
                visibleTraces === 0
              ) {
                // if we already isolated a single trace and we double click on it, or if there are no traces visible, show all
                trace.visible = true;
              } else {
                // otherwise, hide all
                trace.visible = "legendonly";
              }
            });
            setPlotData(e.data);
            return false;
          }}
          style={{ width: "100%", height: "100%" }}
        />
      </div>
      {showModelFits && (
        <Box
          className={classes.controlRow}
          sx={(theme) => ({ ...softButtonsSx(theme), mx: 2, mt: 1 })}
        >
          {modelGroups.length > 0 && (
            <Select
              value={modelGroups
                .filter((g) => shownModels.has(g.key))
                .map((g) => g.key)}
              onChange={(e) =>
                setShownModels(new Set(e.target.value as string[]))
              }
              size="small"
              multiple
              displayEmpty
              inputProps={{ "aria-label": "Model fits" }}
              sx={{
                flex: 1,
                minWidth: 0,
                borderRadius: 2,
                bgcolor: "background.paper",
                "& .MuiSelect-select": { py: 0.75 },
              }}
              renderValue={(selected) => (
                <Box className={classes.controlRow}>
                  <Typography className={classes.controlLabel}>
                    Model fits
                  </Typography>
                  <Box
                    sx={{
                      display: "flex",
                      flexWrap: "wrap",
                      gap: 0.5,
                      flex: 1,
                      minWidth: 0,
                    }}
                  >
                    {modelGroups
                      .filter((g) => selected.includes(g.key))
                      .map((g) => (
                        <RemovableChip
                          key={g.key}
                          size="small"
                          label={`${DASH_GLYPH[selectedFitFor(g).dash || "solid"]}  ${g.model}`}
                          onDelete={() =>
                            setShownModels(
                              new Set(selected.filter((k) => k !== g.key)),
                            )
                          }
                        />
                      ))}
                  </Box>
                  <Typography
                    variant="caption"
                    sx={{ color: "text.secondary", whiteSpace: "nowrap" }}
                  >
                    {selected.length > 0
                      ? `${selected.length} of ${modelGroups.length}`
                      : `${modelGroups.length} model${modelGroups.length > 1 ? "s" : ""}`}
                  </Typography>
                </Box>
              )}
            >
              {modelGroups.map((g) => {
                const selected = selectedFitFor(g);
                const multi = g.runs.length > 1;
                return (
                  <MenuItem
                    key={g.key}
                    value={g.key}
                    dense
                    sx={{ flexWrap: "wrap", py: 0 }}
                  >
                    <Checkbox size="small" checked={shownModels.has(g.key)} />
                    <Box component="span" sx={{ width: "2.5rem" }}>
                      {DASH_GLYPH[selected.dash || "solid"]}
                    </Box>
                    {g.model}
                    <Box
                      onClick={(e) => e.stopPropagation()}
                      onMouseDown={(e) => e.stopPropagation()}
                      sx={{
                        display: "flex",
                        alignItems: "center",
                        ml: "auto",
                        pl: 3,
                        cursor: "default",
                      }}
                    >
                      {multi && (
                        <Tooltip title="Previous run">
                          <IconButton
                            size="small"
                            sx={{ p: 0 }}
                            onClick={() => cycleRun(g, -1)}
                          >
                            <ChevronLeftIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      )}
                      <Tooltip
                        title={
                          multi
                            ? `Run ${runIndex(g) + 1} of ${g.runs.length}`
                            : ""
                        }
                      >
                        <Typography
                          variant="caption"
                          onClick={(e) => {
                            if (multi) {
                              setRunMenu({
                                anchor: e.currentTarget,
                                key: g.key,
                              });
                            }
                          }}
                          sx={{
                            color: "text.secondary",
                            ...(multi ? { cursor: "pointer" } : { mr: 2.5 }),
                          }}
                        >
                          {runShort(selected)}
                        </Typography>
                      </Tooltip>
                      {multi && (
                        <Tooltip title="Next run">
                          <IconButton
                            size="small"
                            sx={{ p: 0 }}
                            onClick={() => cycleRun(g, 1)}
                          >
                            <ChevronRightIcon fontSize="small" />
                          </IconButton>
                        </Tooltip>
                      )}
                      <Tooltip title="Posterior corner plot">
                        <IconButton
                          size="small"
                          sx={{ p: 0.25, ml: 1 }}
                          onClick={() => openCorner(selected, g.key)}
                        >
                          <ScatterPlotIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    </Box>
                  </MenuItem>
                );
              })}
            </Select>
          )}
          {!isReadOnly && (
            <Button
              secondary
              size="small"
              onClick={() => setRunFitOpen(true)}
              data-testid="photometry-run-fit"
            >
              Run fit
            </Button>
          )}
        </Box>
      )}
      <RequestSpectrumDialog
        objId={obj_id}
        spectrum={spectrumToRequest}
        onClose={() => setSpectrumToRequest(null)}
      />
      <PhotometryCutoutStrip
        pins={cutoutPins}
        filterColors={filter2color}
        onRemove={(candid) =>
          setCutoutPins((pins) => pins.filter((pin) => pin.candid !== candid))
        }
        onClear={() => setCutoutPins([])}
      />
      <Dialog
        open={runFitOpen}
        onClose={() => setRunFitOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>Run fit</DialogTitle>
        <DialogContent>
          <div style={{ paddingTop: 8 }}>
            <AnalysisForm
              obj_id={obj_id}
              analysisTypes={FIT_ANALYSIS_TYPES}
              onStarted={() => setRunFitOpen(false)}
            />
          </div>
        </DialogContent>
      </Dialog>
      <Menu
        open={!!runMenu}
        anchorEl={runMenu?.anchor}
        onClose={() => setRunMenu(null)}
      >
        {runMenu &&
          modelGroups
            .find((g) => g.key === runMenu.key)
            ?.runs.map((r) => (
              <MenuItem
                key={r.id}
                selected={r.id === selectedRun[runMenu.key]}
                onClick={() => {
                  setSelectedRun((prev) => ({ ...prev, [runMenu.key]: r.id! }));
                  setShownModels((prev) => new Set(prev).add(runMenu.key));
                  if (corner && corner.key === runMenu.key)
                    openCorner(r, runMenu.key);
                  setRunMenu(null);
                }}
              >
                {runShort(r)}
              </MenuItem>
            ))}
      </Menu>
      <Dialog open={!!corner} onClose={() => setCorner(null)} maxWidth="md">
        <DialogTitle>Posterior — {corner?.title}</DialogTitle>
        <DialogContent>
          {corner?.loading ? (
            <CircularProgress />
          ) : corner?.posterior ? (
            <CornerPlot posterior={corner.posterior} />
          ) : (
            <Typography variant="body2">
              No posterior samples stored for this fit.
            </Typography>
          )}
        </DialogContent>
      </Dialog>
      {hasOpticalPhotometry && isSolarSystemTab && (
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: {
              xs: "1fr",
              sm: "repeat(2, 1fr)",
              md: "repeat(3, 1fr)",
            },
            columnGap: { xs: "1rem", md: "2rem" },
            width: "100%",
            padding: "0.5rem 1rem 0 1rem",
          }}
        >
          <SolarSystemControls
            ctrl={solarSystemCtrl}
            gridItemClass={classes.gridItem}
          />
        </Box>
      )}
      {!needsOpticalForTab &&
        isLightCurveTab &&
        (xrayResult.hidden > 0 || xrayReferences.length > 0) && (
          <Box
            sx={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 1.5,
              px: 2,
              pt: 0.5,
            }}
          >
            {xrayResult.hidden > 0 && (
              <Typography variant="caption" color="text.secondary">
                {xrayResult.hidden} X-ray{" "}
                {xrayResult.hidden === 1
                  ? "measurement is"
                  : "measurements are"}{" "}
                hidden on the current log axis.
              </Typography>
            )}
            {xrayReferences.map((reference) => (
              <Link
                key={reference}
                href={reference}
                target="_blank"
                rel="noreferrer"
                variant="caption"
              >
                X-ray DOI {reference.replace("https://doi.org/", "")}
              </Link>
            ))}
          </Box>
        )}
      {!needsOpticalForTab && isLightCurveTab && (
        <ControlsPanel>
          {guided && (
            <Box
              onClick={() => setShowGuidedControls(!showGuidedControls)}
              sx={{
                mx: -2,
                my: -1.5,
                px: 2,
                py: 0.5,
                cursor: "pointer",
                userSelect: "none",
              }}
            >
              <Typography variant="subtitle2">
                Plot options
                <CollapseToggle
                  open={showGuidedControls}
                  onToggle={() => setShowGuidedControls(!showGuidedControls)}
                  label="plot options"
                />
              </Typography>
            </Box>
          )}
          {tabIndex === 2 && (
            <Box className={classes.controlRow} sx={{ flexWrap: "wrap" }}>
              <Typography className={classes.controlLabel}>Period</Typography>
              <Slider
                size="small"
                aria-label="Period"
                value={Number(period)}
                onChange={(_e, newValue) => setPeriod(newValue)}
                valueLabelDisplay="auto"
                step={0.1}
                min={0.1}
                max={365}
                sx={{ flex: "1 1 12rem", mx: 1 }}
              />
              {showControls ? (
                <>
                  <TextField
                    value={period}
                    onChange={(e) => setPeriod(e.target.value)}
                    type="number"
                    size="small"
                    slotProps={{
                      htmlInput: {
                        step: 0.1,
                        min: 0.1,
                        max: 365,
                        "aria-label": "Period",
                      },
                    }}
                    sx={{ width: "7rem", bgcolor: "background.paper" }}
                  />
                  <Select
                    value={periodUnit}
                    onChange={(e) => setPeriodUnit(e.target.value)}
                    size="small"
                    sx={{ bgcolor: "background.paper" }}
                  >
                    <MenuItem value="minutes">minutes</MenuItem>
                    <MenuItem value="hours">hours</MenuItem>
                    <MenuItem value="days">days</MenuItem>
                  </Select>
                  <Button
                    size="small"
                    variant="outlined"
                    onClick={() => setPeriod(period * 2)}
                  >
                    ×2
                  </Button>
                  <Button
                    size="small"
                    variant="outlined"
                    onClick={() => setPeriod(period / 2)}
                  >
                    ÷2
                  </Button>
                  <PeriodAnnotationDialog
                    obj_id={obj_id}
                    period={period}
                    periodUnit={periodUnit}
                  />
                </>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  {period} {periodUnit}
                </Typography>
              )}
            </Box>
          )}
          {showControls && (
            <>
              {tabIndex === 2 && (
                <Box
                  sx={{
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "center",
                    columnGap: 4,
                    rowGap: 1.5,
                  }}
                >
                  <Box
                    className={classes.controlRow}
                    sx={{ flex: "1 1 16rem", maxWidth: "28rem" }}
                  >
                    <Typography className={classes.controlLabel}>
                      Smoothing
                    </Typography>
                    <Slider
                      size="small"
                      aria-label="Smoothing"
                      value={Number(smoothing)}
                      onChange={(_e, newValue) => setSmoothing(newValue)}
                      valueLabelDisplay="auto"
                      step={1}
                      min={0}
                      max={100}
                      sx={{ flex: 1, mx: 1 }}
                    />
                    <TextField
                      value={smoothing}
                      onChange={(e) => setSmoothing(e.target.value)}
                      type="number"
                      size="small"
                      slotProps={{
                        htmlInput: {
                          step: 1,
                          min: 0,
                          max: 100,
                          "aria-label": "Smoothing",
                        },
                      }}
                      sx={{ width: "5.5rem", bgcolor: "background.paper" }}
                    />
                  </Box>
                  <Box className={classes.controlRow}>
                    <Typography className={classes.controlLabel}>
                      Phases
                    </Typography>
                    <Typography variant="body2">1</Typography>
                    <Switch
                      size="small"
                      checked={phase === 2}
                      onChange={() => setPhase(phase === 2 ? 1 : 2)}
                      slotProps={{ input: { "aria-label": "Two phases" } }}
                    />
                    <Typography variant="body2">2</Typography>
                  </Box>
                </Box>
              )}
              <Box
                sx={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  columnGap: 4,
                  rowGap: 1.5,
                }}
              >
                {(tabIndex === 0 || tabIndex === 1) && (
                  <PhotometryTimeBinControl
                    widthMinutes={timeBinMinutes}
                    onWidthChange={setTimeBinMinutes}
                    rowClassName={classes.controlRow}
                    labelClassName={classes.controlLabel}
                  />
                )}
                <MarkerSizeControl
                  markerSize={markerSize}
                  onMarkerSizeChange={setMarkerSize}
                  rowClassName={classes.controlRow}
                  labelClassName={classes.controlLabel}
                />
                {(tabToPlotType(tabIndex) === "flux" ||
                  (tabToPlotType(tabIndex) === "mag" &&
                    (photStats?.hasRadio || photStats?.hasXray))) && (
                  <Box className={classes.controlRow}>
                    <Typography className={classes.controlLabel}>
                      Flux unit
                    </Typography>
                    <Select
                      value={fluxUnit}
                      onChange={(e) => setFluxUnit(e.target.value)}
                      size="small"
                      sx={{ bgcolor: "background.paper" }}
                    >
                      {Object.keys(FLUX_UNIT_FACTORS).map((unit) => (
                        <MenuItem key={unit} value={unit}>
                          {unit}
                        </MenuItem>
                      ))}
                    </Select>
                  </Box>
                )}
                {availableXrayQuantities.length > 1 &&
                  (tabIndex === 0 || tabIndex === 1) && (
                    <Box className={classes.controlRow}>
                      <Typography className={classes.controlLabel}>
                        X-ray quantity
                      </Typography>
                      <Select
                        value={displayedXrayQuantity ?? ""}
                        onChange={(e) =>
                          setSelectedXrayQuantity(
                            e.target.value as XrayQuantity,
                          )
                        }
                        size="small"
                        sx={{ bgcolor: "background.paper" }}
                      >
                        {availableXrayQuantities.map((key) => (
                          <MenuItem key={key} value={key}>
                            {XRAY_QUANTITIES[key].label}
                          </MenuItem>
                        ))}
                      </Select>
                    </Box>
                  )}
                {cadences.length > 1 && (
                  <Box className={classes.controlRow}>
                    <Typography className={classes.controlLabel}>
                      Cadence
                    </Typography>
                    <Select
                      value={selectedCadence}
                      onChange={(e) => setSelectedCadence(e.target.value)}
                      size="small"
                      sx={{ bgcolor: "background.paper" }}
                    >
                      <MenuItem value="all">All</MenuItem>
                      {cadences.map((cadence) => (
                        <MenuItem key={cadence} value={cadence}>
                          {cadence}
                        </MenuItem>
                      ))}
                    </Select>
                  </Box>
                )}
              </Box>
              <Box
                sx={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  columnGap: 3,
                  rowGap: 0.5,
                }}
              >
                <Tooltip
                  title={
                    showExtinctionCorrection
                      ? "Non-detections are hidden when extinction correction is enabled"
                      : ""
                  }
                >
                  <FormControlLabel
                    control={
                      <Switch
                        size="small"
                        checked={showNonDetections && !showExtinctionCorrection}
                        onChange={() =>
                          setShowNonDetections(!showNonDetections)
                        }
                        disabled={showExtinctionCorrection}
                      />
                    }
                    label="Non-detections"
                  />
                </Tooltip>
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      checked={showForcedPhotometry}
                      onChange={() =>
                        setshowForcedPhotometry(!showForcedPhotometry)
                      }
                    />
                  }
                  label="Forced photometry"
                />
                <Tooltip
                  title={`Measurements below ${LOW_SIGNIFICANCE_SNR}σ are drawn at their limiting magnitude. Turn this on to plot the measured value instead.`}
                >
                  <FormControlLabel
                    control={
                      <Switch
                        size="small"
                        checked={showLowSignificance}
                        onChange={() =>
                          setShowLowSignificance(!showLowSignificance)
                        }
                      />
                    }
                    label={`Points <${LOW_SIGNIFICANCE_SNR}σ`}
                  />
                </Tooltip>
                {tabToPlotType(tabIndex) === "flux" && (
                  <Tooltip title="Plots the measured flux with its uncertainty, so a source fainter than the reference keeps its negative value instead of becoming an upper limit.">
                    <FormControlLabel
                      control={
                        <Switch
                          size="small"
                          checked={showNegativeFlux}
                          onChange={() =>
                            setNegativeFluxChoice(!showNegativeFlux)
                          }
                        />
                      }
                      label="Negative flux"
                    />
                  </Tooltip>
                )}
                {(tabToPlotType(tabIndex) === "flux" ||
                  (tabToPlotType(tabIndex) === "mag" &&
                    (photStats?.hasRadio || photStats?.hasXray))) && (
                  <FormControlLabel
                    control={
                      <Switch
                        size="small"
                        checked={displayFluxAxisInLog}
                        onChange={() =>
                          setPlotAxes((current) => ({
                            ...current,
                            logFlux: !current.logFlux,
                          }))
                        }
                      />
                    }
                    label="Log flux"
                  />
                )}
                {t0 && (
                  <Tooltip title={t0InRange ? "" : "T0 is out of range"}>
                    <FormControlLabel
                      control={
                        <Switch
                          size="small"
                          disabled={!t0InRange}
                          checked={displayXAxisSinceT0}
                          onChange={() =>
                            setPlotAxes((current) =>
                              withLogTimeSinceT0(current, !current.sinceT0),
                            )
                          }
                        />
                      }
                      label="Time since T0"
                    />
                  </Tooltip>
                )}
                {t0 && displayXAxisSinceT0 && (
                  <FormControlLabel
                    control={
                      <Switch
                        size="small"
                        checked={displayXAxisInlog}
                        onChange={() =>
                          setPlotAxes((current) => ({
                            ...current,
                            logTime: !current.logTime,
                          }))
                        }
                      />
                    }
                    label="Log time"
                  />
                )}
                {config?.usePhotometryValidation && (
                  <Tooltip title="Show only photometry points that have been validated">
                    <FormControlLabel
                      control={
                        <Switch
                          size="small"
                          checked={showOnlyValidated}
                          onChange={() =>
                            setShowOnlyValidated(!showOnlyValidated)
                          }
                        />
                      }
                      label="Validated only"
                    />
                  </Tooltip>
                )}
              </Box>
              {duplicateOptions?.length > 0 && (
                <Box className={classes.controlRow}>
                  <Typography className={classes.controlLabel}>
                    Possible duplicates
                  </Typography>
                  <Select
                    value={selectedDuplicates as any}
                    onChange={(e: any) => {
                      if (e.target.value.includes("Select all")) {
                        if (
                          e.target.value?.length !==
                          duplicateOptions.length + 1
                        ) {
                          setSelectedDuplicates(
                            duplicateOptions.map((d) => d.obj_id),
                          );
                        } else {
                          setSelectedDuplicates([]);
                        }
                      } else {
                        setSelectedDuplicates(e.target.value);
                      }
                    }}
                    size="small"
                    multiple
                    displayEmpty
                    sx={{
                      flex: 1,
                      maxWidth: "40rem",
                      bgcolor: "background.paper",
                    }}
                    renderValue={(selected: any) => {
                      const duplicatesValue = duplicateOptions.filter((d) =>
                        selected.includes(d.obj_id),
                      );
                      if (duplicatesValue.length === 0) {
                        return (
                          <Typography variant="body2" color="text.secondary">
                            None
                          </Typography>
                        );
                      }
                      return (
                        <Box
                          sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}
                        >
                          {duplicatesValue.map((d) => (
                            <RemovableChip
                              key={d.obj_id}
                              label={`${d.obj_id} (${d.separation.toFixed(2)}")`}
                              size="small"
                              onDelete={() =>
                                setSelectedDuplicates(
                                  selected.filter((id: any) => id !== d.obj_id),
                                )
                              }
                            />
                          ))}
                        </Box>
                      );
                    }}
                  >
                    {duplicateOptions.length > 1 && (
                      <MenuItem value="Select all" key="Select all">
                        <Checkbox
                          size="small"
                          checked={
                            selectedDuplicates.length ===
                            duplicateOptions.length
                          }
                        />
                        Select all
                      </MenuItem>
                    )}
                    {duplicateOptions.map((d) => (
                      <MenuItem key={d.obj_id} value={d.obj_id}>
                        <Checkbox
                          checked={selectedDuplicates.includes(d.obj_id)}
                          size="small"
                        />
                        {d.obj_id} ({d.separation.toFixed(2)} arcsec)
                      </MenuItem>
                    ))}
                  </Select>
                </Box>
              )}
            </>
          )}
        </ControlsPanel>
      )}
    </div>
  );
};

export default PhotometryPlot;
