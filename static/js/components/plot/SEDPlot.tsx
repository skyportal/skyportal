import { useMemo, useState } from "react";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import Box from "@mui/material/Box";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Slider from "@mui/material/Slider";
import Switch from "@mui/material/Switch";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { decomposeColor, useTheme } from "@mui/material/styles";

import { useGetConfigQuery } from "../../ducks/config";
import { BASE_LAYOUT, plotAxisTheme, plotCanvasTheme, rgba } from "../../utils";
import { ControlsPanel, MarkerSizeControl } from "./PhotometryControls";
import {
  bestSampledMjd,
  buildSed,
  FLUX_UNIT_FACTORS,
  frequencyHz,
  nuFnu,
  type MjdRange,
  type SedMeasurement,
  type SedPoint,
} from "./sed";

const Plot = createPlotlyComponent(Plotly);

const ALL_EPOCHS = 0;
const EPOCH_WIDTHS_DAYS = [1, 3, 10, 30, 100];

const INSTRUMENT_COLORS = {
  light: [
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
  ],
  dark: [
    "#338ced",
    "#e76624",
    "#00a888",
    "#d28e05",
    "#e24d8b",
    "#0aac23",
    "#9887ef",
    "#eb6263",
  ],
};
// Every instrument is a circle until the colors run out.
const INSTRUMENT_SYMBOLS = [
  "circle",
  "square",
  "diamond",
  "triangle-up",
  "pentagon",
  "star",
  "cross",
];

const formatFrequency = (hz: number) =>
  hz < 1e12
    ? `${(hz / 1e9).toPrecision(4)} GHz`
    : `${(hz / 1e12).toPrecision(4)} THz`;

interface SEDPlotProps {
  obj_id: string;
  measurements: SedMeasurement[];
  fluxUnit: string;
  onFluxUnitChange: (unit: string) => void;
  showExtinctionCorrection?: boolean;
  markerSize: any;
  onMarkerSizeChange: (size: any) => void;
  rowClassName: string;
  labelClassName: string;
  height?: string | undefined;
  mode?: string;
}

/** Spectral energy distribution: flux against wavelength, one point per band. */
const SEDPlot = ({
  obj_id,
  measurements,
  fluxUnit,
  onFluxUnitChange,
  showExtinctionCorrection = false,
  markerSize,
  onMarkerSizeChange,
  rowClassName,
  labelClassName,
  height = "65vh",
  mode = "desktop",
}: SEDPlotProps) => {
  const theme = useTheme();
  const { data: config } = useGetConfigQuery() as { data: any };
  const wavelengths = config?.bandpassesWavelengths;

  const [showNuFnu, setShowNuFnu] = useState(false);
  const [showLimits, setShowLimits] = useState(true);
  const [epochWidth, setEpochWidth] = useState(ALL_EPOCHS);
  const [epochMjd, setEpochMjd] = useState<number | null>(null);

  const [mjdMin, mjdMax] = useMemo(
    () =>
      measurements.reduce<MjdRange>(
        ([min, max], { mjd }) => [Math.min(min, mjd), Math.max(max, mjd)],
        [Infinity, -Infinity],
      ),
    [measurements],
  );
  const center = useMemo(
    () => epochMjd ?? bestSampledMjd(measurements, epochWidth) ?? mjdMax,
    [epochMjd, measurements, epochWidth, mjdMax],
  );

  const sed = useMemo(
    () =>
      buildSed(measurements, wavelengths ?? {}, {
        mjdRange:
          epochWidth === ALL_EPOCHS
            ? null
            : [center - epochWidth / 2, center + epochWidth / 2],
        correctExtinction: showExtinctionCorrection,
      }),
    [measurements, wavelengths, epochWidth, center, showExtinctionCorrection],
  );

  // From every epoch, so an instrument keeps its color as the window moves.
  const instruments = useMemo(
    () => [
      ...new Set(
        buildSed(measurements, wavelengths ?? {}).map((p) => p.instrument),
      ),
    ],
    [measurements, wavelengths],
  );

  const unit = showNuFnu ? "erg s⁻¹ cm⁻²" : fluxUnit;
  const toDisplay = (flux: number, wavelength: number) =>
    showNuFnu
      ? nuFnu(flux, wavelength)
      : flux * (FLUX_UNIT_FACTORS[fluxUnit] ?? 1);

  const hoverText = (point: SedPoint) => {
    const value = toDisplay(point.flux, point.wavelength).toPrecision(4);
    const error = toDisplay(point.fluxerr, point.wavelength).toPrecision(2);
    const epochs =
      point.mjdMin === point.mjdMax
        ? point.mjdMin.toFixed(3)
        : `${point.mjdMin.toFixed(3)} to ${point.mjdMax.toFixed(3)}`;
    return [
      `<b>${point.instrument}/${point.filter}</b>`,
      `${point.wavelength.toPrecision(4)} µm (${formatFrequency(frequencyHz(point.wavelength))})`,
      point.isLimit ? `< ${value} ${unit}` : `${value} ± ${error} ${unit}`,
      `MJD: ${epochs}`,
      `Points: ${point.count}`,
      ...(point.origin ? [`Origin: ${point.origin}`] : []),
      ...(point.obj_id !== obj_id ? [`Object: ${point.obj_id}`] : []),
    ].join("<br>");
  };

  const colors = INSTRUMENT_COLORS[theme.palette.mode];
  const traces = instruments.flatMap((instrument, index) => {
    const { values } = decomposeColor(colors[index % colors.length]!);
    const symbol =
      INSTRUMENT_SYMBOLS[
        Math.floor(index / colors.length) % INSTRUMENT_SYMBOLS.length
      ];
    const marker = (opacity: number) => ({
      color: rgba(values, opacity),
      size: markerSize,
      line: { color: rgba(values, 1), width: 1 },
    });
    const ofInstrument = sed.filter((p) => p.instrument === instrument);
    const detections = ofInstrument.filter((p) => !p.isLimit);
    const limits = showLimits ? ofInstrument.filter((p) => p.isLimit) : [];
    const shared = (points: SedPoint[]) => ({
      type: "scatter",
      mode: "markers",
      name: instrument,
      legendgroup: instrument,
      x: points.map((p) => p.wavelength),
      y: points.map((p) => toDisplay(p.flux, p.wavelength)),
      text: points.map(hoverText),
      hovertemplate: "%{text}<extra></extra>",
      hoverlabel: {
        bgcolor: theme.palette.background.paper,
        font: { size: 14 },
        align: "left",
      },
    });
    return [
      ...(detections.length > 0
        ? [
            {
              ...shared(detections),
              error_y: {
                type: "data",
                array: detections.map((p) =>
                  toDisplay(p.fluxerr, p.wavelength),
                ),
                visible: true,
                color: rgba(values, 0.5),
                width: 1,
                thickness: 2,
              },
              marker: { ...marker(0.3), symbol },
            },
          ]
        : []),
      ...(limits.length > 0
        ? [
            {
              ...shared(limits),
              name: `${instrument} (limit)`,
              showlegend: detections.length === 0,
              marker: { ...marker(0.1), symbol: "triangle-down" },
            },
          ]
        : []),
    ];
  });

  const axis = {
    ...BASE_LAYOUT,
    ...plotAxisTheme(theme),
    type: "log",
    exponentformat: "power",
  };

  if (instruments.length === 0) {
    return (
      <Typography sx={{ p: 2 }}>
        No photometry to build a spectral energy distribution from.
      </Typography>
    );
  }

  return (
    <Box data-testid="sed-plot">
      {traces.length === 0 ? (
        <Typography sx={{ p: 2 }}>
          No photometry in this time window.
        </Typography>
      ) : (
        <Plot
          data={traces as any}
          layout={
            {
              ...plotCanvasTheme(theme),
              autosize: true,
              margin: { l: 70, r: 30, t: 30, b: 75 },
              // Kept while the window slides; reset when the y axis changes.
              uirevision: `${showNuFnu}/${fluxUnit}`,
              xaxis: { ...axis, title: { text: "Wavelength (µm)" } },
              yaxis: {
                ...axis,
                title: {
                  text: `${showNuFnu ? "νF<sub>ν</sub>" : "F<sub>ν</sub>"}${showExtinctionCorrection ? " (Extinction-Corrected)" : ""} (${unit})`,
                },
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
                  line: { color: theme.palette.text.secondary, width: 1 },
                },
              ],
              showlegend: true,
              legend:
                mode === "desktop"
                  ? { x: 1.01, y: 1, yanchor: "top", font: { size: 14 } }
                  : { orientation: "h", x: 0, y: -0.25, yanchor: "top" },
            } as any
          }
          config={{ displaylogo: false, responsive: true } as any}
          useResizeHandler
          style={{ width: "100%", height }}
        />
      )}
      <ControlsPanel>
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            columnGap: 4,
            rowGap: 1.5,
          }}
        >
          <Box className={rowClassName}>
            <Typography className={labelClassName}>Y axis</Typography>
            <Select
              size="small"
              sx={{ bgcolor: "background.paper" }}
              value={showNuFnu ? "nuFnu" : "Fnu"}
              onChange={(e) => setShowNuFnu(e.target.value === "nuFnu")}
              inputProps={{ "aria-label": "SED y axis" }}
            >
              <MenuItem value="Fnu">
                <span>
                  F<sub>ν</sub>
                </span>
              </MenuItem>
              <MenuItem value="nuFnu">
                <span>
                  νF<sub>ν</sub>
                </span>
              </MenuItem>
            </Select>
          </Box>
          {!showNuFnu && (
            <Box className={rowClassName}>
              <Typography className={labelClassName}>Flux unit</Typography>
              <Select
                size="small"
                sx={{ bgcolor: "background.paper" }}
                value={fluxUnit}
                onChange={(e) => onFluxUnitChange(e.target.value)}
                inputProps={{ "aria-label": "SED flux unit" }}
              >
                {Object.keys(FLUX_UNIT_FACTORS).map((option) => (
                  <MenuItem key={option} value={option}>
                    {option}
                  </MenuItem>
                ))}
              </Select>
            </Box>
          )}
          <Box className={rowClassName}>
            <Typography className={labelClassName}>Time window</Typography>
            <Select
              size="small"
              sx={{ bgcolor: "background.paper" }}
              value={epochWidth}
              onChange={(e) => setEpochWidth(Number(e.target.value))}
              inputProps={{ "aria-label": "SED time window" }}
            >
              <MenuItem value={ALL_EPOCHS}>All epochs</MenuItem>
              {EPOCH_WIDTHS_DAYS.map((days) => (
                <MenuItem key={days} value={days}>
                  {days === 1 ? "1 day" : `${days} days`}
                </MenuItem>
              ))}
            </Select>
          </Box>
          {epochWidth !== ALL_EPOCHS && (
            <Box
              className={rowClassName}
              sx={{ gap: 2, flex: "1 1 18rem", maxWidth: "32rem" }}
            >
              <Slider
                size="small"
                aria-label="SED window center"
                value={center}
                min={mjdMin}
                max={mjdMax}
                step={epochWidth / 10}
                onChange={(_e, value) => setEpochMjd(value as number)}
              />
              <Typography className={labelClassName}>
                MJD {center.toFixed(2)}
              </Typography>
            </Box>
          )}
          <MarkerSizeControl
            markerSize={markerSize}
            onMarkerSizeChange={onMarkerSizeChange}
            rowClassName={rowClassName}
            labelClassName={labelClassName}
          />
        </Box>
        <Tooltip
          describeChild
          title="Each point is the weighted mean flux of one band in the time window. Below 3σ it is drawn as an upper limit."
        >
          <FormControlLabel
            sx={{ alignSelf: "flex-start" }}
            control={
              <Switch
                size="small"
                checked={showLimits}
                onChange={() => setShowLimits(!showLimits)}
              />
            }
            label="Upper limits"
          />
        </Tooltip>
      </ControlsPanel>
    </Box>
  );
};

export default SEDPlot;
