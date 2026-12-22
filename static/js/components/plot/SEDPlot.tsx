import { useMemo, useState } from "react";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import Box from "@mui/material/Box";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Slider from "@mui/material/Slider";
import Switch from "@mui/material/Switch";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import { useGetConfigQuery } from "../../ducks/config";
import { BASE_LAYOUT, plotAxisTheme, plotCanvasTheme } from "../../utils";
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
// One fewer than the colors, so a color and symbol pair repeats only after 56.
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
    const color = colors[index % colors.length];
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
                color,
                thickness: 1.5,
              },
              marker: {
                color,
                size: 10,
                symbol: INSTRUMENT_SYMBOLS[index % INSTRUMENT_SYMBOLS.length],
                line: { color: theme.palette.background.paper, width: 1 },
              },
            },
          ]
        : []),
      ...(limits.length > 0
        ? [
            {
              ...shared(limits),
              name: `${instrument} (limit)`,
              showlegend: detections.length === 0,
              marker: {
                color,
                size: 10,
                symbol: "triangle-down-open",
                line: { width: 1.5 },
              },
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
  const label = { fontSize: "0.875rem", color: "text.secondary" };
  const row = { display: "flex", alignItems: "center", gap: 1 };
  const select = { bgcolor: "background.paper", fontSize: "0.875rem" };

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
              margin: { l: 80, r: 30, t: 30, b: 75 },
              // Kept while the window slides; reset when the y axis changes.
              uirevision: `${showNuFnu}/${fluxUnit}`,
              xaxis: { ...axis, title: { text: "Wavelength (µm)" } },
              yaxis: {
                ...axis,
                title: {
                  text: `${showNuFnu ? "νF<sub>ν</sub>" : "F<sub>ν</sub>"} (${unit})`,
                },
              },
              showlegend: true,
              legend:
                mode === "desktop"
                  ? { x: 1, y: 1, yanchor: "top", font: { size: 14 } }
                  : { orientation: "h", x: 0, y: -0.25, yanchor: "top" },
            } as any
          }
          config={{ displaylogo: false, responsive: true } as any}
          useResizeHandler
          style={{ width: "100%", height }}
        />
      )}
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          columnGap: 4,
          rowGap: 1.5,
          mx: 2,
          mt: 1,
          px: 2,
          py: 1.5,
          borderRadius: 2,
          bgcolor: "action.hover",
          "& .MuiFormControlLabel-label": { fontSize: "0.875rem" },
          "& .MuiOutlinedInput-input": { py: 0.75 },
        }}
      >
        <Box sx={row}>
          <Typography sx={label}>Y axis</Typography>
          <Select
            size="small"
            sx={select}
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
          <Box sx={row}>
            <Typography sx={label}>Flux unit</Typography>
            <Select
              size="small"
              sx={select}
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
        <Box sx={row}>
          <Typography sx={label}>Time window</Typography>
          <Select
            size="small"
            sx={select}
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
          <Box sx={{ ...row, gap: 2, flex: "1 1 18rem", maxWidth: "32rem" }}>
            <Slider
              size="small"
              aria-label="SED window center"
              value={center}
              min={mjdMin}
              max={mjdMax}
              step={epochWidth / 10}
              onChange={(_e, value) => setEpochMjd(value as number)}
            />
            <Typography sx={{ ...label, whiteSpace: "nowrap" }}>
              MJD {center.toFixed(2)}
            </Typography>
          </Box>
        )}
        <FormControlLabel
          control={
            <Switch
              size="small"
              checked={showLimits}
              onChange={() => setShowLimits(!showLimits)}
            />
          }
          label="Upper limits"
        />
        <Typography variant="caption" color="text.secondary">
          Each point is the weighted mean flux of one band in the time window;
          below 3σ it becomes an upper limit.
        </Typography>
      </Box>
    </Box>
  );
};

export default SEDPlot;
