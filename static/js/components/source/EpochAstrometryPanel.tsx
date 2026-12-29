// The source annotation format and plot views follow Howard Isaacson's MIT-licensed MNTLEAF prototype.
import { useMemo, useState } from "react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import Typography from "@mui/material/Typography";
import { type Theme, useTheme } from "@mui/material/styles";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import { plotAxisTheme, plotCanvasTheme } from "../../utils";
import EmptyText from "../EmptyText";
import SeriesChip from "../plot/SeriesChip";
import {
  type AstrometryFrame,
  type AstrometrySeries,
  type AstrometryView,
  astrometryFrames,
  astrometryPlotCoordinates,
  projectedError,
  skyPlaneErrorSegments,
} from "./epochAstrometry";

const Plot = createPlotlyComponent(Plotly);
const VIEWS: AstrometryView[] = ["sky", "ra", "dec"];

// Ordered so that neighbors stay distinct for color-blind readers.
const SERIES_COLORS = {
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
// Plotly symbols, with the CSS clip path that draws the same shape on a chip.
const MARKERS = [
  { symbol: "circle", clipPath: "circle()" },
  { symbol: "square", clipPath: "inset(5%)" },
  { symbol: "diamond", clipPath: "polygon(50% 0, 100% 50%, 50% 100%, 0 50%)" },
  { symbol: "triangle-up", clipPath: "polygon(50% 5%, 100% 95%, 0 95%)" },
  {
    symbol: "cross",
    clipPath:
      "polygon(33% 0, 67% 0, 67% 33%, 100% 33%, 100% 67%, 67% 67%, 67% 100%, 33% 100%, 33% 67%, 0 67%, 0 33%, 33% 33%)",
  },
];

interface SeriesStyle {
  color: string;
  modelColor: string;
  symbol: string;
  clipPath: string;
}

function seriesStyles(
  series: AstrometrySeries[],
  { palette }: Theme,
): Map<number, SeriesStyle> {
  const colors = SERIES_COLORS[palette.mode];
  return new Map(
    series.map(({ id }, index) => {
      const color =
        series.length > 1
          ? colors[index % colors.length]!
          : palette.primary.main;
      const modelColor =
        series.length > 1
          ? color
          : palette.mode === "dark"
            ? palette.warning.light
            : palette.warning.dark;
      return [id, { color, modelColor, ...MARKERS[index % MARKERS.length]! }];
    }),
  );
}

function AstrometryPlot({
  frame,
  shown,
  styles,
  view,
  showModel,
}: {
  frame: AstrometryFrame;
  shown: AstrometrySeries[];
  styles: Map<number, SeriesStyle>;
  view: AstrometryView;
  showModel: boolean;
}) {
  const theme = useTheme();
  const { type, unit } = frame;
  const several = styles.size > 1;
  const isSky = view === "sky";
  const coordinate = view === "ra" ? "ra" : "dec";
  const suffix = type === "absolute" ? "" : " offset";
  const raLabel =
    type === "gaia_scan" ? "RA offset (Δα cos δ₀)" : `RA${suffix}`;
  const decLabel = `Dec${suffix}`;
  const title =
    view === "sky" ? "RA vs Dec" : view === "ra" ? "RA vs time" : "Dec vs time";
  const [timeScale, ...otherScales] = new Set(
    shown.map((item) => item.timeScale),
  );
  const xLabel = isSky
    ? `${raLabel} [${unit}]`
    : timeScale && !otherScales.length
      ? `MJD (${timeScale})`
      : "MJD";
  const yLabel = `${coordinate === "ra" ? raLabel : decLabel} [${unit}]`;
  const axis = plotAxisTheme(theme);
  const observations = shown.flatMap(({ id, name, points, ...item }) => {
    const { color, symbol } = styles.get(id)!;
    const prefix = several ? `<b>${name}</b><br>` : "";
    const scale = several && item.timeScale ? ` (${item.timeScale})` : "";
    const positions = {
      type: "scatter",
      mode: "markers",
      ...astrometryPlotCoordinates(points, view),
      marker: {
        color,
        size: 7,
        symbol: points.map((point) =>
          point.calculatedAcrossScan ? `${symbol}-open` : symbol,
        ),
      },
      ...(isSky
        ? {}
        : {
            error_y: {
              type: "data",
              array: points.map(
                (point) => projectedError(point, coordinate) || Number.NaN,
              ),
              visible: true,
              color,
            },
          }),
      text: points.map(({ mjd, scanAngle, calculatedAcrossScan }) => {
        const epoch = `${prefix}MJD ${mjd.toFixed(5)}${scale}`;
        if (scanAngle === undefined) return epoch;
        const provenance = calculatedAcrossScan
          ? "<br>Calculated across-scan position"
          : "";
        return `${epoch}<br>Scan angle ${scanAngle.toFixed(2)}°${provenance}`;
      }),
      hovertemplate: "%{text}<br>x %{x:.8~g}<br>y %{y:.8~g}<extra></extra>",
    };
    return isSky
      ? [
          {
            ...skyPlaneErrorSegments(points),
            type: "scatter",
            mode: "lines",
            line: { color, width: 1.5 },
            hoverinfo: "skip",
          },
          positions,
        ]
      : [positions];
  });
  const models = shown.flatMap(({ id, name, model }) =>
    showModel && model
      ? [
          {
            ...astrometryPlotCoordinates(model.points, view),
            type: "scatter",
            mode: "lines",
            name: model.name ?? "Best-fit model",
            line: {
              color: styles.get(id)!.modelColor,
              dash: "dash",
              width: 2,
            },
            customdata: model.points.map((point) => point.mjd),
            hovertemplate: `${several ? `<b>${name}</b><br>` : ""}Best-fit model<br>MJD %{customdata:.5f}<br>x %{x:.8~g}<br>y %{y:.8~g}<extra></extra>`,
          },
        ]
      : [],
  );

  return (
    <Grid size={view === "sky" ? 12 : { xs: 12, lg: 6 }} sx={{ minWidth: 0 }}>
      <Typography component="h4" variant="subtitle2">
        {title}
      </Typography>
      <Plot
        data={[...models, ...observations]}
        layout={{
          ...plotCanvasTheme(theme),
          autosize: true,
          showlegend: false,
          // Keeps the zoom when a dataset or model is switched on or off.
          uirevision: frame.key,
          margin: { l: 65, r: 16, t: 12, b: 55 },
          xaxis: {
            ...axis,
            title: { text: xLabel },
            automargin: true,
            ...(isSky ? {} : { tickformat: ".6~f" }),
          },
          yaxis: {
            ...axis,
            title: { text: yLabel },
            automargin: true,
            ...(isSky && type !== "absolute"
              ? { scaleanchor: "x", scaleratio: 1 }
              : {}),
          },
        }}
        config={{ responsive: true, displaylogo: false }}
        style={{ width: "100%", height: 320 }}
        useResizeHandler
      />
    </Grid>
  );
}

function frameDescription(
  { type, reference }: AstrometryFrame,
  shownCount: number,
): string {
  if (type === "absolute") return "Absolute positions.";
  if (reference) {
    return `Offsets from RA ${reference.ra}°, Dec ${reference.dec}°.`;
  }
  return shownCount > 1
    ? "No reference position is stated for these offsets, so a constant shift between datasets may not be real."
    : "Offsets from an unstated reference position.";
}

function FramePlots({
  frame,
  hidden,
  styles,
  separate,
  keepAxes,
  expanded,
}: {
  frame: AstrometryFrame;
  hidden: Set<number>;
  styles: Map<number, SeriesStyle>;
  separate: boolean;
  keepAxes: boolean;
  expanded: boolean;
}) {
  const [showModel, setShowModel] = useState(true);
  const { type, reference, series } = frame;
  const shown = series.filter(({ id }) => !hidden.has(id));
  if (!shown.length && !keepAxes) return null;

  const several = styles.size > 1;
  const models = shown.flatMap(({ model }) => model ?? []);
  const modelNames = models.flatMap(({ name }) => name ?? []).join(", ");

  return (
    <Box sx={separate ? { mt: 2 } : {}}>
      {separate && (
        <Typography variant="subtitle1">
          {shown.map(({ name }) => name).join(", ")}
        </Typography>
      )}
      {type === "gaia_scan" ? (
        <Typography variant="body2" color="text.secondary">
          {reference &&
            `Tangent point (ICRS) ${reference.ra.toFixed(6)}°, ${reference.dec.toFixed(6)}°. `}
          The sky plot shows uncertainties along the scan axes. The time plots
          show their projections.
          {shown.some(({ points }) =>
            points.some((point) => point.calculatedAcrossScan),
          ) &&
            " Open markers use a calculated across-scan position and show only the along-scan uncertainty."}
        </Typography>
      ) : (
        several && (
          <Typography variant="body2" color="text.secondary">
            {frameDescription(frame, shown.length)}
          </Typography>
        )
      )}
      {shown
        .filter(({ points, totalPoints }) => totalPoints > points.length)
        .map(({ id, name, points, totalPoints }) => (
          <Typography key={id} variant="body2" color="text.secondary">
            {several && `${name}: `}
            Showing {points.length.toLocaleString()} of{" "}
            {totalPoints.toLocaleString()} epochs.
          </Typography>
        ))}
      {models.length > 0 && (
        <FormControlLabel
          control={
            <Checkbox
              checked={showModel}
              onChange={(_, checked) => setShowModel(checked)}
            />
          }
          label={`Show best-fit model${models.length > 1 ? "s" : ""}${modelNames && ` (${modelNames})`}`}
        />
      )}
      {expanded && (
        <Grid container spacing={2} sx={{ mt: 1 }}>
          {VIEWS.map((view) => (
            <AstrometryPlot
              key={view}
              frame={frame}
              shown={shown}
              styles={styles}
              view={view}
              showModel={showModel}
            />
          ))}
        </Grid>
      )}
    </Box>
  );
}

export default function EpochAstrometryPanel({
  series,
}: {
  series: AstrometrySeries[];
}) {
  const theme = useTheme();
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [expanded, setExpanded] = useState(true);
  const frames = useMemo(() => astrometryFrames(series), [series]);
  if (!series[0]) return null;

  const styles = seriesStyles(series, theme);
  const noneShown = series.every(({ id }) => hidden.has(id));
  const toggle = (id: number) => {
    const next = new Set(hidden);
    if (!next.delete(id)) next.add(id);
    setHidden(next);
  };
  // Shows only this dataset, or all of them if it is already the only one.
  const isolate = (id: number) => {
    const others = series.map((item) => item.id).filter((item) => item !== id);
    setHidden(new Set(others.every((item) => hidden.has(item)) ? [] : others));
  };

  return (
    <Accordion
      disableGutters
      expanded={expanded}
      onChange={(_, open) => setExpanded(open)}
    >
      <AccordionSummary
        expandIcon={<ExpandMoreIcon />}
        id="epoch-astrometry-header"
        aria-controls="epoch-astrometry-content"
      >
        <Typography variant="h6">Epoch Astrometry</Typography>
      </AccordionSummary>
      <AccordionDetails>
        {series.length > 1 || noneShown ? (
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mb: 1 }}>
            {series.map(({ id, name }) => {
              const { color, clipPath } = styles.get(id)!;
              return (
                <SeriesChip
                  key={id}
                  label={name}
                  swatches={[{ color, clipPath }]}
                  shown={!hidden.has(id)}
                  tooltip="Double-click to show only this dataset"
                  onToggle={() => toggle(id)}
                  onIsolate={() => isolate(id)}
                />
              );
            })}
          </Box>
        ) : (
          <Typography variant="subtitle1">{series[0].name}</Typography>
        )}
        {frames.length > 1 && (
          <Typography variant="body2" color="text.secondary">
            Datasets with different coordinate types or reference positions are
            plotted separately.
          </Typography>
        )}
        {noneShown && <EmptyText>All datasets are switched off.</EmptyText>}
        {frames.map((frame, index) => (
          <FramePlots
            key={frame.key}
            frame={frame}
            hidden={hidden}
            styles={styles}
            separate={frames.length > 1}
            // Empty axes hold the page still for the second click of a double click.
            keepAxes={noneShown && index === 0}
            expanded={expanded}
          />
        ))}
      </AccordionDetails>
    </Accordion>
  );
}
