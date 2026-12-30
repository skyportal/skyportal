import { alpha, useTheme } from "@mui/material/styles";
import { useGetProfileQuery } from "../../ducks/profile";
import { useEffect, useState, useMemo, useRef, useCallback } from "react";

import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import Slider from "@mui/material/Slider";
import Switch from "@mui/material/Switch";
import Tooltip from "@mui/material/Tooltip";
import FormControlLabel from "@mui/material/FormControlLabel";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import { makeStyles } from "tss-react/mui";
import Button from "../Button";
import ModelFitPicker from "./ModelFitPicker";

import { useGetAnalysesQuery } from "../../ducks/source";
import {
  buildModelSpectrumTraces,
  describeFit,
  fluxAxisTitle,
  formatObservedAt,
  ModelSpectrumFit,
  spectrumKey,
} from "./modelSpectrumTraces";
import {
  buildSymlogTicks,
  computeSymlogLinthresh,
  computeSymlogRange,
  symlogForward,
} from "./symlogAxis";
import {
  BASE_LAYOUT,
  legibleLineColors,
  plotAxisTheme,
  plotCanvasTheme,
  C,
  colorScaleRainbow,
  LINES,
  mean,
  median,
  smoothing_func,
} from "../../utils";

const Plot = createPlotlyComponent(Plotly);

// Overlaid fits are darker (lighter in dark mode) than the bright rainbow the
// spectra use, and each also gets a dash so overlapping fits stay apart. The
// first fit is drawn in the theme's text color.
const MODEL_OVERLAY_COLORS = {
  light: ["#0F6E56", "#993556", "#993C1D", "#3C3489"],
  dark: ["#5DCAA5", "#ED93B1", "#F0997B", "#AFA9EC"],
};
const MODEL_OVERLAY_DASHES = ["solid", "dash", "dot", "dashdot", "longdash"];

const useStyles = makeStyles()(() => ({
  gridContainerLines: {
    display: "grid",
    gridAutoFlow: "row",
    gridTemplateColumns: "repeat(auto-fit, minmax(5rem, auto))",
    gap: "0.5rem",
    width: "100%",
    padding: "0.5rem 1rem 0 1rem",
  },
  gridItemLines: {
    display: "flex",
    flexDirection: "row",
    justifyContent: "flex-start",
    alignItems: "center",
    width: "fit-content",
  },
  gridContainer: {
    display: "grid",
    gridAutoFlow: "row",
    gridTemplateColumns: "repeat(auto-fit, minmax(16rem, 1fr))",
    rowGap: "0.5rem",
    columnGap: "2rem",
    width: "100%",
    padding: "1rem 1rem 0 1rem",
  },
  gridItem: {
    display: "flex",
    flexDirection: "column",
    justifyContent: "flex-start",
    alignItems: "left",
    gap: 0,
    width: "100%",
  },
  sliderContainer: {
    display: "flex",
    flexDirection: "row",
    justifyContent: "flex-start",
    alignItems: "center",
    gap: "1rem",
    width: "100%",
    paddingLeft: "0.5rem",
    "& > .MuiTextField-root": {
      width: "8.5rem",
      marginTop: 0,
      marginBottom: 0,
    },
  },
  lineColor: {
    width: "0.8rem",
    height: "1.4rem",
    borderRadius: "0.25rem 0 0 0.25rem",
    marginRight: "-0.25rem",
    zIndex: 1,
  },
}));

interface SpectraPlotProps {
  spectra: any[];
  sourceId?: string;
  redshift?: number;
  mode?: string;
  plotStyle?: {
    height?: string;
  };
}

const SpectraPlot = ({
  spectra,
  sourceId,
  redshift = 0,
  mode = "desktop",
  plotStyle = { height: "55vh" },
}: SpectraPlotProps) => {
  const muiTheme = useTheme();
  // Memoize to keep plotLayout referentially stable; a fresh object each render
  // rebuilt the layout and reset the user's zoom on redshift-slider changes.
  const axisTheme = useMemo(() => plotAxisTheme(muiTheme), [muiTheme]);
  const { classes } = useStyles();
  const plotRef = useRef<any>(null);
  const [data, setData] = useState<any>(null);
  const [plotData, setPlotData] = useState<any>(null);

  const [selectedLines, setSelectedLines] = useState<any[]>([]);

  const propRedshift =
    typeof redshift === "number" && Number.isFinite(redshift) ? redshift : 0;

  const [vExpInput, setVExpInput] = useState<any>(0);
  const [redshiftInput, setRedshiftInput] = useState<number>(propRedshift);
  const prevPropRedshiftRef = useRef<number>(propRedshift);
  const [smoothingInput, setSmoothingInput] = useState<any>(0);

  // Sync the slider when the source or host redshift changes (e.g. saved via
  // SourceRedshift or loaded asynchronously from broker hosts), while keeping
  // manual slider drags intact across unrelated re-renders.
  useEffect(() => {
    if (prevPropRedshiftRef.current !== propRedshift) {
      prevPropRedshiftRef.current = propRedshift;
      setRedshiftInput(propRedshift);
    }
  }, [propRedshift]);
  const [rawFlux, setRawFlux] = useState(false);
  const [logFlux, setLogFlux] = useState(false);
  const [customWavelengthInput, setCustomWavelengthInput] = useState<any>(0);

  const [specStats, setSpecStats] = useState<any>(null);

  const [layoutReset, setLayoutReset] = useState(1);
  const lastKnownXRangeRef = useRef<any>(null);
  const isSyncingRef = useRef(false);

  const { preferences } = useGetProfileQuery().data ?? {};
  const spectroscopyButtons = (preferences as any)?.spectroscopyButtons;

  // Best-fit model spectra from spectral-classification analyses (e.g.
  // SNID-SAGE, NGSF) to overlay on demand -- the analog of the photometry
  // model-lightcurve overlay. Fetched by obj (the spectra carry obj_id).
  const objId = sourceId ?? spectra[0]?.obj_id;
  const fitSpectrumKey = useCallback(
    (spectrum: any) =>
      !sourceId || spectrum.obj_id === sourceId
        ? spectrumKey(spectrum.instrument_name, spectrum.observed_at)
        : undefined,
    [sourceId],
  );
  const { data: objAnalyses } = useGetAnalysesQuery(
    { analysis_resource_type: "obj", params: { objID: objId } },
    { skip: !objId },
  );
  const modelSpectrumFits = useMemo<ModelSpectrumFit[]>(() => {
    const fitSpectra = sourceId
      ? spectra.filter((s) => s.obj_id === sourceId)
      : spectra;
    return (
      ((objAnalyses as any[]) || [])
        .filter((a) => a.obj_id === objId && a.model_spectrum)
        .map((a) => describeFit(a, fitSpectra))
        // A stable order: oldest spectrum first, then by service name.
        .sort((a, b) => (a.sortKey || "").localeCompare(b.sortKey || ""))
    );
  }, [objAnalyses, objId, sourceId, spectra]);
  // Overlaid fits and their style slot; default none (opt-in, like the
  // photometry overlay). A fit keeps its slot while shown so the picker matches
  // the plot.
  const [shownModelIds, setShownModelIds] = useState<
    Map<string | number, number>
  >(new Map());
  const toggleModelFit = (key: string | number) =>
    setShownModelIds((prev) => {
      const next = new Map(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        const used = new Set(next.values());
        const free = MODEL_OVERLAY_DASHES.findIndex((_, i) => !used.has(i));
        next.set(key, free >= 0 ? free : next.size);
      }
      return next;
    });
  const fitStyles = useMemo(() => {
    const colors = [
      muiTheme.palette.text.primary,
      ...MODEL_OVERLAY_COLORS[
        muiTheme.palette.mode === "dark" ? "dark" : "light"
      ],
    ];
    return new Map(
      [...shownModelIds].map(([key, slot]) => [
        key,
        {
          color: colors[slot % colors.length]!,
          dash: MODEL_OVERLAY_DASHES[slot % MODEL_OVERLAY_DASHES.length]!,
        },
      ]),
    );
  }, [shownModelIds, muiTheme]);
  // The fit hovered in the picker, emphasized in the plot.
  const [hoveredFit, setHoveredFit] = useState<string | number | null>(null);
  const highlightedFit =
    hoveredFit !== null && shownModelIds.has(hoveredFit) ? hoveredFit : null;

  // Memoize user custom lines to avoid recreating on every render
  const userCustomLines = useMemo(() => {
    return Object.entries(spectroscopyButtons || {}).map(
      ([name, { color, wavelengths }]: [string, any]) => ({
        name,
        color,
        x: wavelengths,
      }),
    );
  }, [spectroscopyButtons]);

  // Memoize the combined lines array to avoid recreating on every render
  const allLines = useMemo(
    () =>
      legibleLineColors(
        LINES.concat(userCustomLines),
        muiTheme.palette.mode === "dark",
      ),
    [userCustomLines, muiTheme.palette.mode],
  );

  const [types, setTypes] = useState<any[]>([]);
  const [selectedType, setSelectedType] = useState<string>();
  const tabIndex = Math.max(0, types.indexOf(selectedType));
  // Each plotted spectrum's line color, for the picker's spectrum swatches.
  const spectrumColors = useMemo(() => {
    const plotted = ((data as any[]) || []).filter(
      (s) => s.type === types[tabIndex],
    );
    const colors = new Map<string, string>();
    plotted.forEach((s, i) => {
      const key = fitSpectrumKey(s);
      if (key) colors.set(key, colorScaleRainbow(i, plotted.length - 1));
    });
    return colors;
  }, [data, types, tabIndex, fitSpectrumKey]);

  // Memoize helper functions that don't depend on state
  const findTypes = useCallback((spectraData: any[]) => {
    const spectrumTypes = new Set<any>();
    spectraData.forEach((spectrum) => {
      if (spectrum.type && spectrum.type !== "") {
        spectrumTypes.add(spectrum.type);
      }
    });
    // Sort by alphabetical order descending
    return Array.from(spectrumTypes).sort((a, b) => (a < b ? 1 : -1));
  }, []);

  const prepareSpectra = useCallback(
    (spectraData: any[], spectrumTypes: any[], raw = false) => {
      const stats: any = {};
      const fluxesByType: Record<string, number[]> = {};
      spectrumTypes.forEach((type) => {
        stats[type] = {
          flux: {
            min: 0,
            max: 0,
            maxLines: 0,
            range: [0, 1],
            linthresh: 1,
            symlogRange: [-1, 1],
          },
          wavelength: { min: 100000, max: 0, range: [0, 100000] },
        };
        fluxesByType[type] = [];
      });

      const newSpectra = spectraData
        .map((spectrum) => {
          let normfac = Math.abs(median(spectrum.fluxes));
          normfac = normfac !== 0.0 ? normfac : 1e-20;

          const fluxes_plotted = spectrum.fluxes.map(
            (flux: number) => flux / (raw ? 1 : normfac),
          );

          // Filter out NaN values efficiently
          const validIndices = [];
          for (let i = 0; i < fluxes_plotted.length; i++) {
            if (
              fluxes_plotted[i] != null &&
              spectrum.wavelengths[i] != null &&
              !Number.isNaN(fluxes_plotted[i]) &&
              !Number.isNaN(spectrum.wavelengths[i])
            ) {
              validIndices.push(i);
            }
          }

          if (validIndices.length === 0) return null;

          const wavelengths = validIndices.map((i) => spectrum.wavelengths[i]);
          const fluxes = validIndices.map((i) => fluxes_plotted[i]);

          // Pre-compute hover text
          const text = wavelengths.map(
            (wavelength, index) =>
              `Wavelength: ${wavelength?.toFixed(3)}<br>Flux: ${
                raw ? fluxes[index]?.toPrecision(4) : fluxes[index]?.toFixed(3)
              }<br>Telescope: ${spectrum.telescope_name}<br>Instrument: ${
                spectrum.instrument_name
              }<br>Source: ${spectrum.obj_id}<br>Observed at (UTC): ${spectrum.observed_at}<br>PI: ${
                spectrum.pi || ""
              }<br>Origin: ${spectrum.origin || ""}`,
          );

          // Update stats
          let minWavelength = Infinity;
          let maxWavelength = -Infinity;
          let minFlux = Infinity;
          let maxFlux = -Infinity;
          for (let i = 0; i < wavelengths.length; i += 1) {
            const w = wavelengths[i];
            const f = fluxes[i];
            if (w < minWavelength) minWavelength = w;
            if (w > maxWavelength) maxWavelength = w;
            if (f < minFlux) minFlux = f;
            if (f > maxFlux) maxFlux = f;
            fluxesByType[spectrum.type]?.push(f);
          }
          stats[spectrum.type].wavelength.min = Math.min(
            stats[spectrum.type].wavelength.min,
            minWavelength,
          );
          stats[spectrum.type].wavelength.max = Math.max(
            stats[spectrum.type].wavelength.max,
            maxWavelength,
          );
          stats[spectrum.type].flux.min = Math.min(
            stats[spectrum.type].flux.min,
            minFlux,
          );

          // Handle outlier flux peaks
          const medianFlux = median(fluxes);
          const meanFlux = mean(fluxes);

          if (maxFlux > 10 * medianFlux || maxFlux > 10 * meanFlux) {
            const sortedFluxes = fluxes
              .filter((f: number) => f >= 0)
              .sort((a: number, b: number) => a - b);
            const q1 = sortedFluxes[Math.floor(sortedFluxes.length * 0.25)];
            const q3 = sortedFluxes[Math.floor(sortedFluxes.length * 0.75)];
            const upperFence = q3 + 1.5 * (q3 - q1);
            stats[spectrum.type].flux.max = Math.max(
              stats[spectrum.type].flux.max,
              upperFence,
            );
          } else {
            stats[spectrum.type].flux.max = Math.max(
              stats[spectrum.type].flux.max,
              maxFlux,
            );
          }

          stats[spectrum.type].flux.maxLines = Math.max(
            stats[spectrum.type].flux.maxLines,
            maxFlux,
          );

          return {
            ...spectrum,
            normfac,
            fluxes_plotted: fluxes,
            wavelengths,
            text,
          };
        })
        .filter(Boolean);

      // Finalize stats ranges
      spectrumTypes.forEach((type) => {
        stats[type].wavelength.range = [
          stats[type].wavelength.min - 100,
          stats[type].wavelength.max + 100,
        ];
        stats[type].flux.range = [0, stats[type].flux.max * 1.05];
        const linthresh = computeSymlogLinthresh(fluxesByType[type] || []);
        stats[type].flux.linthresh = linthresh;
        stats[type].flux.symlogRange = computeSymlogRange(
          stats[type].flux.min,
          stats[type].flux.maxLines,
          linthresh,
        );
      });

      return [newSpectra, stats];
    },
    [],
  );

  const createTraces = (
    spectraData: any,
    spectrumTypes: any,
    tabValue: any,
    smoothingValue: any = 0,
    existingPlotData: any,
  ) => {
    if (spectraData !== null && specStats !== null) {
      const spectraFiltered = spectraData.filter(
        (spectrum: any) => spectrum.type === spectrumTypes[tabValue],
      );

      const existingTracesVisibilities: any = {};
      if (existingPlotData) {
        existingPlotData.forEach((trace: any) => {
          if (trace.dataType === "Spectrum") {
            existingTracesVisibilities[trace.spectrumId] = trace.visible;
          }
        });
      }

      // Two spectra from one instrument on one night are common, so the time
      // is what distinguishes them.
      const formatTraceName = (spectrum: any) => {
        const name = `${spectrum.instrument_name} (${formatObservedAt(spectrum.observed_at)})`;
        return sourceId && spectrum.obj_id !== sourceId
          ? `${name} · ${spectrum.obj_id}`
          : name;
      };

      // With fits shown, spectra without one go faint grey so the fits and the
      // spectra they were made against stand out; if no fit can be matched to
      // a plotted spectrum, all spectra fade instead.
      const plottedKeys = new Set(spectraFiltered.map(fitSpectrumKey));
      const shownFits = modelSpectrumFits.filter((f) =>
        shownModelIds.has(f.id as string | number),
      );
      const fittedKeys = new Set(
        shownFits
          .map((f) => f.sourceKey)
          .filter((k) => k && plottedKeys.has(k)),
      );
      const highlightedKey = shownFits.find(
        (f) => f.id === highlightedFit,
      )?.sourceKey;
      const spectrumColor = (spectrum: any, color: string) => {
        if (shownFits.length === 0) return color;
        if (fittedKeys.size === 0) return alpha(color, 0.35);
        const key = fitSpectrumKey(spectrum);
        if (!fittedKeys.has(key)) {
          return alpha(muiTheme.palette.text.secondary, 0.15);
        }
        return highlightedKey && highlightedKey !== key
          ? alpha(color, 0.3)
          : color;
      };

      const fluxStats = specStats[spectrumTypes[tabValue]].flux;
      const toDisplayY = (ys: number[]) =>
        logFlux ? ys.map((y) => symlogForward(y, fluxStats.linthresh)) : ys;

      const traces = spectraFiltered.map((spectrum: any, index: number) => {
        const name = formatTraceName(spectrum);
        const existingTraceVisibility = existingPlotData
          ? existingTracesVisibilities[spectrum.id]
          : true;
        const linearY =
          smoothingValue === 0
            ? spectrum.fluxes_plotted
            : smoothing_func([...spectrum.fluxes_plotted], smoothingValue);

        const trace = {
          mode: "lines",
          type: "scatter",
          dataType: "Spectrum",
          spectrumId: spectrum.id,
          x: spectrum.wavelengths,
          y: toDisplayY(linearY),
          text: spectrum.text,
          name,
          legendgroup: `${spectrum.id}`,
          line: {
            shape: "hvh",
            width: 0.85,
            color: spectrumColor(
              spectrum,
              colorScaleRainbow(index, spectraFiltered.length - 1),
            ),
          },
          hoverlabel: {
            bgcolor: muiTheme.palette.background.paper,
            font: { size: 14 },
            align: "left",
          },
          visible: existingTraceVisibility,
          hovertemplate: "%{text}<extra></extra>",
        };

        return trace;
      });

      // Always create the original (unsmoothed) traces in the background
      // They start as invisible and only show when smoothing > 0
      const tracesOriginal = spectraFiltered.map((spectrum: any) => {
        const name = formatTraceName(spectrum);
        const existingTraceVisibility = existingPlotData
          ? existingTracesVisibilities[spectrum.id]
          : true;

        const trace = {
          mode: "lines",
          type: "scatter",
          dataType: "SpectrumNoSmooth",
          spectrumId: spectrum.id,
          x: spectrum.wavelengths,
          y: toDisplayY(spectrum.fluxes_plotted),
          name,
          legendgroup: `${spectrum.id}`,
          line: {
            shape: "hvh",
            width: 0.85,
            color: `rgba(100, 100, 100, 0.2)`,
          },
          hoverinfo: "skip",
          visible: smoothingValue > 0 ? existingTraceVisibility : false,
          showlegend: false,
        };
        return trace;
      });

      const allTraces = [...traces, ...tracesOriginal];

      const redshift_value = redshiftInput || 0;
      const denom = 1 + redshift_value;
      const secondaryAxisX = {
        x: [
          specStats[spectrumTypes[tabValue]].wavelength.min / denom,
          specStats[spectrumTypes[tabValue]].wavelength.max / denom,
        ],
        y: logFlux
          ? [...fluxStats.symlogRange]
          : [fluxStats.min, fluxStats.max],
        mode: "markers",
        type: "scatter",
        name: "secondaryAxisX",
        dataType: "secondaryAxisX",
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
      return [...allTraces, secondaryAxisX];
    }
    return [];
  };

  const createLineTraces = () => {
    // Pre-create the y-axis array once instead of recreating it for each line
    const fluxStats = specStats[types[tabIndex]].flux;
    const [yStart, yEnd] = logFlux
      ? fluxStats.symlogRange
      : [0, fluxStats.maxLines * 1.05 || 1.05];
    const yArray = Array.from(
      { length: 100 },
      (_, i) => yStart + (yEnd - yStart) * (i / 99),
    );

    const lineTraces = allLines
      .map((line: any) => {
        const isVisible = selectedLines.includes(line.name);
        return line.x.map((x: number) => {
          const redshiftedX =
            line?.fixed === true ? x : x * (1 + (redshiftInput || 0));
          const shiftedX =
            line?.fixed === true
              ? x
              : redshiftedX / (1 + (parseFloat(vExpInput) || 0) / C);
          return {
            type: "scatter",
            mode: "lines",
            dataType: "spectraLine",
            lineIdentifier: `${line.name}_${x}`, // unique identifier for this specific line
            x: Array(100).fill(shiftedX),
            y: yArray,
            line: {
              color: line.color,
              width: 1,
            },
            hovertemplate: `Name: ${line.name}<br>Rest Wavelength: ${x?.toFixed(
              3,
            )} Å<br>Wavelength: ${redshiftedX?.toFixed(3)} Å<extra></extra>`,
            name: line.name,
            legendgroup: line.name,
            showlegend: false,
            visible: isVisible,
          };
        });
      })
      .flat();

    // add a placeholder for the customWavelengthInput
    let value = parseFloat(customWavelengthInput) || 0;
    const redshiftedX = value * (1 + (redshiftInput || 0));
    const shiftedX = redshiftedX / (1 + (parseFloat(vExpInput) || 0) / C);

    lineTraces.push({
      type: "scatter",
      mode: "lines",
      dataType: "spectraLine",
      lineIdentifier: `Custom_Wavelength_${customWavelengthInput}`, // unique identifier for this specific line
      x: Array(100).fill(shiftedX),
      y: yArray,
      line: {
        color: "purple",
        width: 1,
        dash: "dot",
      },
      hovertemplate: `Name: Custom Wavelength<br>Wavelength: ${value?.toFixed(
        3,
      )} Å<br>Redshifted Wavelength: ${(
        value *
        (1 + (redshiftInput || 0))
      )?.toFixed(3)} Å<extra></extra>`,
      name: "Custom Wavelength",
      legendgroup: "Custom Wavelength",
      showlegend: false,
      visible: value !== 0,
    } as any);
    return lineTraces;
  };

  useEffect(() => {
    const spectrumTypes = findTypes(spectra);
    setTypes(spectrumTypes);
    const [newSpectra, newSpecStats] = prepareSpectra(
      spectra,
      spectrumTypes,
      rawFlux,
    );
    setSpecStats(newSpecStats);
    setData(newSpectra);
  }, [spectra, findTypes, prepareSpectra, rawFlux]);

  // Flux scales differ by orders of magnitude (or coordinate transform), so refit y.
  useEffect(() => {
    setLayoutReset((prev) => prev + 1);
  }, [rawFlux, logFlux]);

  // Effect for updating spectrum traces and line traces (full recreation)
  useEffect(() => {
    if (data !== null && types?.length > 0 && specStats !== null) {
      const traces = createTraces(
        data,
        types,
        tabIndex,
        smoothingInput,
        plotData,
      );
      const lineTraces = createLineTraces();
      // Overlay the opted-in best-fit model spectra (normalized to the plot's scale).
      const shownFits = modelSpectrumFits
        .filter((f) => shownModelIds.has(f.id as string | number))
        .map((f) => ({
          ...f,
          dash: fitStyles.get(f.id as string | number)!.dash,
          width: f.id === highlightedFit ? 3 : 2,
        }));
      // In raw mode a model returns to the flux of the spectrum it was fitted
      // against, or to the median of the plotted spectra if that one is not shown.
      const plotted = data.filter(
        (s: any) =>
          s.type === types[tabIndex] && (!sourceId || s.obj_id === sourceId),
      );
      const scaleOf = rawFlux
        ? (fit: ModelSpectrumFit) =>
            plotted.find(
              (s: any) => fit.sourceKey && fitSpectrumKey(s) === fit.sourceKey,
            )?.normfac ??
            (plotted.length ? median(plotted.map((s: any) => s.normfac)) : 1)
        : undefined;
      const linthresh = specStats[types[tabIndex]]?.flux?.linthresh ?? 1;
      const modelTraces = buildModelSpectrumTraces(
        shownFits,
        (i) => {
          const { color } = fitStyles.get(shownFits[i]!.id as string | number)!;
          return highlightedFit !== null && shownFits[i]!.id !== highlightedFit
            ? alpha(color, 0.2)
            : color;
        },
        scaleOf,
        logFlux ? (y) => symlogForward(y, linthresh) : undefined,
      );
      setPlotData([...traces, ...lineTraces, ...modelTraces]);
    }
  }, [
    data,
    types,
    specStats,
    selectedLines,
    tabIndex,
    allLines,
    modelSpectrumFits,
    shownModelIds,
    fitStyles,
    highlightedFit,
    fitSpectrumKey,
    sourceId,
    logFlux,
  ]);

  // Effect for updating only smoothing (update y-values in place)
  useEffect(() => {
    if (plotData !== null && data !== null) {
      const smoothingValue = parseFloat(smoothingInput) || 0;
      const shouldSmooth = smoothingValue > 0;
      const linthresh = specStats?.[types[tabIndex]]?.flux?.linthresh ?? 1;

      // Create a Map for O(1) spectrum lookup instead of repeated O(n) find calls
      const spectrumMap = new Map(data.map((s: any) => [s.id, s]));

      const updatePlotData = (current: any[]) =>
        current.map((trace: any) => {
          if (trace.dataType === "Spectrum") {
            const spectrum: any = spectrumMap.get(trace.spectrumId);
            if (spectrum) {
              const linearY = shouldSmooth
                ? smoothing_func([...spectrum.fluxes_plotted], smoothingValue)
                : spectrum.fluxes_plotted;
              return {
                ...trace,
                y: logFlux
                  ? linearY.map((y: number) => symlogForward(y, linthresh))
                  : linearY,
              };
            }
          } else if (trace.dataType === "SpectrumNoSmooth") {
            // Find the corresponding main spectrum trace to check visibility
            const mainTrace = current.find(
              (t: any) =>
                t.dataType === "Spectrum" && t.spectrumId === trace.spectrumId,
            );
            return {
              ...trace,
              visible:
                shouldSmooth &&
                mainTrace?.visible !== "legendonly" &&
                mainTrace?.visible !== false,
            };
          }
          return trace;
        });
      setPlotData(updatePlotData);
    }
  }, [smoothingInput, data, logFlux, specStats, types, tabIndex]);

  // Effect for updating only line positions when redshift/vExp/customWavelength changes
  useEffect(() => {
    if (plotData !== null && specStats !== null && types?.length > 0) {
      const redshift_val = redshiftInput || 0;
      const vExp_val = parseFloat(vExpInput) || 0;

      const updatePlotData = (current: any[]) =>
        current.map((trace: any) => {
          if (trace.dataType !== "spectraLine") return trace;

          if (trace.name === "Custom Wavelength") {
            let value = parseFloat(customWavelengthInput) || 0;
            const redshiftedX = value * (1 + redshift_val);
            const shiftedX = redshiftedX / (1 + vExp_val / C);

            return {
              ...trace,
              x: Array(100).fill(shiftedX),
              visible: value !== 0,
              hovertemplate: `Name: Custom Wavelength<br>Wavelength: ${value?.toFixed(
                3,
              )} Å<br>Redshifted Wavelength: ${(
                value *
                (1 + redshift_val)
              )?.toFixed(3)} Å<extra></extra>`,
            };
          }

          const originalLine = allLines.find(
            (line: any) => trace.name === line.name,
          );
          if (originalLine) {
            const wavelength = parseFloat(
              trace.lineIdentifier.split("_").pop(),
            );
            const redshiftedX =
              (originalLine as any)?.fixed === true
                ? wavelength
                : wavelength * (1 + redshift_val);
            const shiftedX =
              (originalLine as any)?.fixed === true
                ? wavelength
                : redshiftedX / (1 + vExp_val / C);

            return {
              ...trace,
              x: Array(100).fill(shiftedX),
              hovertemplate: `Name: ${
                originalLine.name
              }<br>Rest Wavelength: ${wavelength?.toFixed(
                3,
              )} Å<br>Wavelength: ${redshiftedX?.toFixed(3)} Å<extra></extra>`,
            };
          }

          return trace;
        });
      setPlotData(updatePlotData);
    }
  }, [vExpInput, redshiftInput, customWavelengthInput, specStats, types]);

  const handleChangeTab = useCallback(
    (_event: any, newValue: number) => {
      setSelectedType(types[newValue]);
      // Reset the layout when changing tabs to reset zoom
      setLayoutReset((prev) => prev + 1);
    },
    [types],
  );

  // Memoize the line toggle handler to prevent creating new functions on each render
  const toggleLine = useCallback((lineName: any) => {
    setSelectedLines((prev) =>
      prev.includes(lineName)
        ? prev.filter((l) => l !== lineName)
        : [...prev, lineName],
    );
  }, []);

  // Memoize the plot layout to prevent re-renders when unrelated state changes
  // We DON'T include redshiftInput in dependencies - instead we update xaxis2 via Plotly.relayout
  // to preserve zoom state. This is intentional to avoid layout recreation on redshift changes.
  /* eslint-disable react-hooks/exhaustive-deps */
  const plotLayout = useMemo(() => {
    if (!specStats || !types[tabIndex]) {
      return {};
    }

    const spectrumType = types[tabIndex];
    const fluxStats = specStats[spectrumType].flux;
    const symlogTicks = logFlux
      ? buildSymlogTicks(
          fluxStats.symlogRange[0],
          fluxStats.symlogRange[1],
          fluxStats.linthresh,
        )
      : null;
    const redshift_value = redshiftInput || 0;
    const denom = 1 + redshift_value;

    return {
      ...plotCanvasTheme(muiTheme),
      uirevision: layoutReset, // Use the number directly instead of string template
      xaxis: {
        title: { text: "Wavelength (Å)" },
        side: "bottom",
        range: [...specStats[spectrumType].wavelength.range],
        tickformat: ".6~f",
        zeroline: false,
        ...BASE_LAYOUT,
        ...axisTheme,
      },
      yaxis: {
        title: {
          text: fluxAxisTitle(
            (data || []).filter((s: any) => s.type === spectrumType),
            rawFlux,
            logFlux,
          ),
        },
        side: "left",
        range: logFlux ? [...fluxStats.symlogRange] : [...fluxStats.range],
        ...BASE_LAYOUT,
        ...axisTheme,
        ...(logFlux && symlogTicks
          ? {
              tickmode: "array",
              tickvals: symlogTicks.tickvals,
              ticktext: symlogTicks.ticktext,
              zeroline: true,
              zerolinewidth: 1.5,
              minor: { showgrid: false, ticks: "" },
            }
          : {}),
      },
      xaxis2: {
        title: { text: "Rest Wavelength (Å)" },
        side: "top",
        overlaying: "x",
        showgrid: false,
        range: specStats[spectrumType].wavelength.range.map(
          (w: number) => w / denom,
        ),
        tickformat: ".6~f",
        zeroline: false,
        ...BASE_LAYOUT,
        ...axisTheme,
      },
      legend: {
        orientation: mode === "desktop" ? "v" : "h",
        yanchor: "top",
        y: mode === "desktop" ? 1 : plotData?.length > 10 ? -0.4 : -0.3,
        x: mode === "desktop" ? 1.02 : 0,
        font: { size: 14 },
        tracegroupgap: 0,
      },
      showlegend: true,
      autosize: true,
      margin: {
        l: 70,
        r: 20,
        b: 75,
        t: 80,
        pad: 0,
      },
      shapes: [
        {
          type: "rect",
          xref: "paper",
          yref: "paper",
          x0: 0,
          y0: 0,
          x1: 1,
          y1: 1,
          line: {
            color: "black",
            width: 1,
          },
        },
      ],
    };
  }, [
    types,
    tabIndex,
    specStats,
    mode,
    plotData?.length,
    layoutReset,
    muiTheme,
    axisTheme,
    data,
    rawFlux,
    logFlux,
  ]);
  /* eslint-enable react-hooks/exhaustive-deps */

  // Use Plotly.relayout to update only the secondary axis when redshift changes
  // This avoids recreating the entire layout object and preserves zoom
  useEffect(() => {
    if (plotRef.current?.el && specStats && types[tabIndex] && plotData) {
      const redshift_value = redshiftInput || 0;
      const spectrumType = types[tabIndex];
      const denom = 1 + redshift_value;
      // If user is zoomed, sync x2 to the current primary x range; else use full mapped range
      const plotElement = plotRef.current.el;
      const currentXRange =
        plotElement?._fullLayout?.xaxis?.range ||
        specStats[spectrumType].wavelength.range;
      const newRange = [currentXRange[0] / denom, currentXRange[1] / denom];

      // Check that the element has been initialized by Plotly with _fullLayout
      if (plotElement._fullLayout?.xaxis2) {
        try {
          // Use Plotly.relayout to update only the secondary axis range
          const currentX2 = plotElement?._fullLayout?.xaxis2?.range;
          if (
            currentX2 &&
            currentX2[0] === newRange[0] &&
            currentX2[1] === newRange[1]
          ) {
            // already in sync; no-op
          } else {
            isSyncingRef.current = true;
            (Plotly as any)
              .relayout(plotElement, { "xaxis2.range": newRange })
              .catch(() => {})
              .finally(() => {
                isSyncingRef.current = false;
              });
          }
          lastKnownXRangeRef.current =
            plotElement?._fullLayout?.xaxis?.range || null;
        } catch (err) {
          // Silently catch errors during initial render
          console.warn("Plotly relayout error:", err);
        }
      }
    }
  }, [redshiftInput, specStats, types, tabIndex, plotData]);

  // Keep secondary axis and symlog y-axis ticks in sync on any zoom/pan/relayout
  const handleRelayout = useCallback(
    (e: any) => {
      const plotElement = plotRef.current?.el;
      if (!plotElement) return;

      if (isSyncingRef.current) return; // prevent re-entrant loops

      const redshift_value = redshiftInput || 0;
      const denom = 1 + redshift_value;
      const updates: Record<string, any> = {};

      // Determine the new primary x range from the event or from the layout
      let x0;
      let x1;
      if (e["xaxis.range[0]"] != null && e["xaxis.range[1]"] != null) {
        x0 = e["xaxis.range[0]"];
        x1 = e["xaxis.range[1]"];
      } else if (plotElement?._fullLayout?.xaxis?.range) {
        [x0, x1] = plotElement._fullLayout.xaxis.range;
      }

      if (x0 != null && x1 != null) {
        lastKnownXRangeRef.current = [x0, x1];
        const target = [x0 / denom, x1 / denom];
        const currentX2 = plotElement?._fullLayout?.xaxis2?.range;
        if (
          !currentX2 ||
          currentX2[0] !== target[0] ||
          currentX2[1] !== target[1]
        ) {
          updates["xaxis2.range"] = target;
        }
      }

      if (logFlux && specStats && types[tabIndex]) {
        const fluxStats = specStats[types[tabIndex]].flux;
        const y0 = e["yaxis.range[0]"];
        const y1 = e["yaxis.range[1]"];
        const yRange =
          y0 != null && y1 != null
            ? [y0, y1]
            : e["yaxis.autorange"]
              ? fluxStats.symlogRange
              : null;
        if (yRange) {
          const ticks = buildSymlogTicks(
            yRange[0],
            yRange[1],
            fluxStats.linthresh,
          );
          updates["yaxis.tickvals"] = ticks.tickvals;
          updates["yaxis.ticktext"] = ticks.ticktext;
        }
      }

      if (Object.keys(updates).length > 0) {
        try {
          isSyncingRef.current = true;
          (Plotly as any)
            .relayout(plotElement, updates)
            .catch(() => {})
            .finally(() => {
              isSyncingRef.current = false;
            });
        } catch (err) {
          console.warn("Plotly relayout sync error:", err);
        }
      }
    },
    [redshiftInput, logFlux, specStats, types, tabIndex],
  );

  // After traces change (e.g., toggling lines), resync x2 to current x range
  useEffect(() => {
    const plotElement = plotRef.current?.el;
    if (!plotElement) return;
    const redshift_value = redshiftInput || 0;
    const denom = 1 + redshift_value;

    // Defer until after Plotly processes the new data
    const id = window.requestAnimationFrame(() => {
      const range =
        plotElement?._fullLayout?.xaxis?.range || lastKnownXRangeRef.current;
      if (range && plotElement?._fullLayout?.xaxis2) {
        try {
          const target = [range[0] / denom, range[1] / denom];
          const currentX2 = plotElement?._fullLayout?.xaxis2?.range;
          if (
            currentX2 &&
            currentX2[0] === target[0] &&
            currentX2[1] === target[1]
          ) {
            return;
          }
          isSyncingRef.current = true;
          (Plotly as any)
            .relayout(plotElement, {
              "xaxis2.range": target,
            })
            .catch(() => {})
            .finally(() => {
              isSyncingRef.current = false;
            });
        } catch (err) {
          // noop
        }
      }
    });
    return () => window.cancelAnimationFrame(id);
  }, [plotData, redshiftInput]);

  // Memoize the plot config to prevent re-renders
  const plotConfig = useMemo(
    () => ({
      displaylogo: false,
      // the native autoScale2d and resetScale2d buttons are not working
      // as they are not resetting to the specified ranges
      // so, we remove them and add our own
      showAxisDragHandles: false,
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
            setLayoutReset((prev) => prev + 1);
          },
        },
      ],
    }),
    [],
  );

  // Memoize event handlers to prevent re-renders
  const handleDoubleClick = useCallback(() => {
    setLayoutReset((prev) => prev + 1);
  }, []);

  const handleLegendDoubleClick = (e: any) => {
    // e contains a curveNumber and a data object (plotting data)
    // we customize the legend double click behavior
    const nbAvailableTraces = e.data.filter(
      (trace: any) => trace.dataType === "Spectrum",
    ).length;
    if (nbAvailableTraces <= 1) {
      // if there's only one trace, do nothing
      return false;
    }
    const visibleTraces = e.data.filter(
      (trace: any) => trace.dataType === "Spectrum" && trace.visible === true,
    ).length;
    const visibleTraceIndex = e.data.findIndex(
      (trace: any) => trace.dataType === "Spectrum" && trace.visible === true,
    );

    // let's create a mapper of spectrum id to main trace visibility
    let spectrumVisibilityMap: any = {};

    // First pass: update Spectrum traces visibility
    let newTraces = e.data.map((trace: any, index: number) => {
      if (trace.dataType !== "Spectrum") {
        return trace;
      }
      let newVisible;
      if (
        // if none are visible, show all
        visibleTraces === 0 ||
        // if one is visible and it's the clicked one, show all
        (visibleTraces === 1 && e.curveNumber === visibleTraceIndex) ||
        // otherwise (multiple visible, or one but not the clicked one),
        // then hide all but the clicked one
        index === e.curveNumber
      ) {
        // show all
        newVisible = true;
      } else {
        // hide all others
        newVisible = "legendonly";
      }
      spectrumVisibilityMap[trace.spectrumId] = newVisible;
      return { ...trace, visible: newVisible };
    });

    // Second pass: update SpectrumNoSmooth traces based on updated Spectrum traces
    // (we only need to perform an update here IF smoothing is active)
    const smoothingValue = parseFloat(smoothingInput) || 0;
    if (smoothingValue > 0) {
      newTraces.forEach((trace: any) => {
        if (trace.dataType === "SpectrumNoSmooth") {
          const newVisible =
            spectrumVisibilityMap[trace.spectrumId] !== "legendonly" &&
            spectrumVisibilityMap[trace.spectrumId] !== false;
          trace.visible = newVisible;
        }
      });
    }
    setPlotData(newTraces);
    // we prevent the default behavior by returning false (otherwise would reset layout)
    return false;
  };

  const handleLegendSingleClick = (e: any) => {
    // reverse the visibility of the clicked trace
    let spectrumId = e.data[e.curveNumber].spectrumId;
    let newVisible: any;
    let newTraces = e.data.map((trace: any, index: number) => {
      if (index === e.curveNumber) {
        // if its true, set to legend only. if legendonly, set to false. if false, set to true.
        if (trace.visible === true) {
          newVisible = "legendonly";
        } else {
          newVisible = true;
        }
        return { ...trace, visible: newVisible };
      }
      return trace;
    });

    // if smoothing is active, we need to update the associated unsmoothed traces as well
    const smoothingValue = parseFloat(smoothingInput) || 0;
    if (smoothingValue > 0) {
      newTraces.forEach((trace: any) => {
        if (
          trace.dataType === "SpectrumNoSmooth" &&
          trace.spectrumId === spectrumId
        ) {
          // keep the unsmoothed version in sync with the main trace
          trace.visible = newVisible === true;
        }
      });
    }
    setPlotData(newTraces);
    // prevent default behavior
    return false;
  };

  return (
    <div style={{ width: "100%", height: "100%" }} id="spectroscopy-plot">
      {types?.length > 1 && (
        <Tabs
          value={tabIndex}
          onChange={handleChangeTab}
          aria-label="spectrum_type_tabs"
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
          {types.map((type) => (
            <Tab label={type} key={type} />
          ))}
        </Tabs>
      )}
      <div
        style={{
          width: "100%",
          height: plotStyle?.height || "55vh",
          overflowX: "scroll",
        }}
      >
        <Plot
          ref={plotRef}
          data={plotData || []}
          layout={plotLayout as any}
          config={plotConfig as any}
          revision={layoutReset}
          useResizeHandler
          style={{ width: "100%", height: "100%" }}
          onDoubleClick={handleDoubleClick}
          onLegendDoubleClick={handleLegendDoubleClick as any}
          onLegendClick={handleLegendSingleClick as any}
          onRelayout={handleRelayout}
        />
      </div>
      <div className={classes.gridContainerLines}>
        {/* we want to display a grid with buttons to toggle each of the lines */}
        {/* the buttons should have a rectangle of the color of the lines, and then the button itself with the name of the line */}
        {allLines.map((line: any) => (
          <div
            className={classes.gridItemLines}
            style={{ gridColumn: line.name.length > 8 ? "span 2" : "span 1" }}
            key={line.name}
          >
            <div
              className={classes.lineColor}
              style={{ backgroundColor: line.color }}
            />
            <Button
              key={line.wavelength}
              onClick={(e: any) => {
                e.stopPropagation();
                e.preventDefault();
                toggleLine(line.name);
              }}
              variant="contained"
              secondary
              size="small"
              style={{
                textTransform: "none",
                whiteSpace: "nowrap",
                maxHeight: "1.4rem",
                backgroundColor: selectedLines.includes(line.name)
                  ? line.color
                  : "#ffffff",
                color: selectedLines.includes(line.name)
                  ? "#ffffff"
                  : "#000000",
              }}
            >
              {line.name}
            </Button>
          </div>
        ))}
      </div>
      {modelSpectrumFits.length > 0 && (
        <ModelFitPicker
          fits={modelSpectrumFits}
          shown={fitStyles}
          onToggle={toggleModelFit}
          onHover={setHoveredFit}
          spectrumColors={spectrumColors}
        />
      )}
      <div className={classes.gridContainer}>
        <div className={classes.gridItem}>
          <Typography id="input-slider">Velocity Expansion (km/s)</Typography>
          <div className={classes.sliderContainer}>
            <Slider
              value={vExpInput}
              onChange={(_e, newValue) => setVExpInput(newValue)}
              aria-labelledby="input-slider"
              valueLabelDisplay="auto"
              step={1}
              min={0}
              max={30000}
            />
            <TextField
              value={vExpInput}
              // Store a number, not the raw string: the Slider shares this
              // state and MUI's Slider throws on a non-numeric value.
              onChange={(e) => setVExpInput(parseFloat(e.target.value) || 0)}
              margin="dense"
              type="number"
              slotProps={{
                htmlInput: {
                  step: 1,
                  min: 0,
                  max: 30000,
                  "aria-labelledby": "input-slider",
                },
              }}
              size="small"
            />
          </div>
        </div>
        <div className={classes.gridItem}>
          <Typography id="input-slider">Redshift</Typography>
          <div className={classes.sliderContainer}>
            <Slider
              value={redshiftInput}
              onChange={(_e, newValue) =>
                setRedshiftInput(
                  Array.isArray(newValue) ? (newValue[0] ?? 0) : newValue,
                )
              }
              aria-labelledby="input-slider"
              valueLabelDisplay="auto"
              step={0.0001}
              min={Math.min(0, redshiftInput)}
              max={Math.max(3, Math.ceil(redshiftInput))}
            />
            <TextField
              value={redshiftInput}
              // Store a number, not the raw string: the Slider shares this
              // state and MUI's Slider throws on a non-numeric value.
              onChange={(e) =>
                setRedshiftInput(parseFloat(e.target.value) || 0)
              }
              margin="dense"
              type="number"
              slotProps={{
                htmlInput: {
                  step: 0.0001,
                  min: Math.min(0, redshiftInput),
                  max: Math.max(3.0, Math.ceil(redshiftInput)),
                  "aria-labelledby": "input-slider",
                },
              }}
              size="small"
            />
          </div>
        </div>
        <div className={classes.gridItem}>
          <Typography id="input-slider">Smoothing</Typography>
          <div className={classes.sliderContainer}>
            <Slider
              value={smoothingInput}
              onChange={(_e, newValue) => setSmoothingInput(newValue)}
              aria-labelledby="input-slider"
              valueLabelDisplay="auto"
              step={1}
              min={0}
              max={100}
            />
            <TextField
              value={smoothingInput}
              // Store a number, not the raw string: the Slider shares this state
              // and MUI's Slider throws on a non-numeric value.
              onChange={(e) =>
                setSmoothingInput(parseFloat(e.target.value) || 0)
              }
              margin="dense"
              type="number"
              slotProps={{
                htmlInput: {
                  step: 1,
                  min: 0,
                  max: 100,
                  "aria-labelledby": "input-slider",
                },
              }}
              size="small"
            />
          </div>
        </div>
        <div className={classes.gridItem}>
          <FormControlLabel
            control={
              <Switch
                checked={rawFlux}
                onChange={(e) => setRawFlux(e.target.checked)}
              />
            }
            label="Raw flux (not normalized)"
          />
          <Tooltip title="Symmetric log y-axis split at 0: compresses bright emission lines while keeping continuum and negative fluxes visible.">
            <FormControlLabel
              control={
                <Switch
                  checked={logFlux}
                  onChange={(e) => setLogFlux(e.target.checked)}
                  data-testid="symlogFluxSwitch"
                />
              }
              label="Log flux (symlog)"
            />
          </Tooltip>
        </div>
        <div className={classes.gridItem}>
          <Typography id="input-slider">Custom Wavelength</Typography>
          <div className={classes.sliderContainer}>
            <Slider
              value={customWavelengthInput}
              onChange={(_e, newValue) => setCustomWavelengthInput(newValue)}
              aria-labelledby="input-slider"
              valueLabelDisplay="auto"
              step={1}
              min={0}
              max={50000}
            />
            <TextField
              value={customWavelengthInput}
              // Store a number, not the raw string: the Slider shares this
              // state and MUI's Slider throws on a non-numeric value.
              onChange={(e) =>
                setCustomWavelengthInput(parseFloat(e.target.value) || 0)
              }
              margin="dense"
              type="number"
              slotProps={{
                htmlInput: {
                  step: 1,
                  min: 0,
                  max: 50000,
                  "aria-labelledby": "input-slider",
                },
              }}
              size="small"
            />
          </div>
        </div>
      </div>
    </div>
  );
};

export default SpectraPlot;
