// The source annotation format and plot views follow Howard Isaacson's MIT-licensed MNTLEAF prototype.
import { useState } from "react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import { plotAxisTheme, plotCanvasTheme } from "../../utils";
import {
  type AstrometrySeries,
  type AstrometryView,
  astrometryPlotCoordinates,
  projectedError,
  skyPlaneErrorSegments,
} from "./epochAstrometry";

const Plot = createPlotlyComponent(Plotly);
const VIEWS: AstrometryView[] = ["sky", "ra", "dec"];

function AstrometryPlot({
  series,
  view,
  showModel,
}: {
  series: AstrometrySeries;
  view: AstrometryView;
  showModel: boolean;
}) {
  const theme = useTheme();
  const { points, type, unit, timeScale } = series;
  const isSky = view === "sky";
  const coordinate = view === "ra" ? "ra" : "dec";
  const suffix = type === "absolute" ? "" : " offset";
  const raLabel =
    type === "gaia_scan" ? "RA offset (Δα cos δ₀)" : `RA${suffix}`;
  const decLabel = `Dec${suffix}`;
  const title =
    view === "sky" ? "RA vs Dec" : view === "ra" ? "RA vs time" : "Dec vs time";
  const xLabel = isSky
    ? `${raLabel} [${unit}]`
    : timeScale
      ? `MJD (${timeScale})`
      : "MJD";
  const yLabel = `${coordinate === "ra" ? raLabel : decLabel} [${unit}]`;
  const color = theme.palette.primary.main;
  const axis = plotAxisTheme(theme);
  const positions = {
    type: "scatter",
    mode: "markers",
    ...astrometryPlotCoordinates(points, view),
    marker: {
      color,
      size: 7,
      symbol: points.map((point) =>
        point.calculatedAcrossScan ? "circle-open" : "circle",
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
      if (scanAngle === undefined) return `MJD ${mjd.toFixed(5)}`;
      const provenance = calculatedAcrossScan
        ? "<br>Calculated across-scan position"
        : "";
      return `MJD ${mjd.toFixed(5)}<br>Scan angle ${scanAngle.toFixed(2)}°${provenance}`;
    }),
    hovertemplate: "%{text}<br>x %{x:.8~g}<br>y %{y:.8~g}<extra></extra>",
  };
  const observations = isSky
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
  const model = showModel && series.model;
  const traces = model
    ? [
        {
          ...astrometryPlotCoordinates(model.points, view),
          type: "scatter",
          mode: "lines",
          name: model.name ?? "Best-fit model",
          line: {
            color:
              theme.palette.mode === "dark"
                ? theme.palette.warning.light
                : theme.palette.warning.dark,
            dash: "dash",
            width: 2,
          },
          customdata: model.points.map((point) => point.mjd),
          hovertemplate:
            "Best-fit model<br>MJD %{customdata:.5f}<br>x %{x:.8~g}<br>y %{y:.8~g}<extra></extra>",
        },
        ...observations,
      ]
    : observations;

  return (
    <Grid size={view === "sky" ? 12 : { xs: 12, lg: 6 }} sx={{ minWidth: 0 }}>
      <Typography component="h4" variant="subtitle2">
        {title}
      </Typography>
      <Plot
        data={traces}
        layout={{
          ...plotCanvasTheme(theme),
          autosize: true,
          showlegend: false,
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

export default function EpochAstrometryPanel({
  series,
}: {
  series: AstrometrySeries[];
}) {
  const [selected, setSelected] = useState<number>();
  const [expanded, setExpanded] = useState(true);
  const [showModel, setShowModel] = useState(true);
  const displayed = series.find((item) => item.id === selected) ?? series[0];
  if (!displayed) return null;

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
        {series.length > 1 ? (
          <TextField
            select
            label="Dataset"
            size="small"
            value={displayed.id}
            onChange={(event) => setSelected(Number(event.target.value))}
            sx={{ mb: 1, minWidth: 200, maxWidth: "100%" }}
          >
            {series.map(({ id, name }) => (
              <MenuItem key={id} value={id}>
                {name}
              </MenuItem>
            ))}
          </TextField>
        ) : (
          <Typography variant="subtitle1">{displayed.name}</Typography>
        )}
        {displayed.type === "gaia_scan" && (
          <Typography variant="body2" color="text.secondary">
            {displayed.reference &&
              `Tangent point (ICRS) ${displayed.reference.ra.toFixed(6)}°, ${displayed.reference.dec.toFixed(6)}°. `}
            The sky plot shows uncertainties along the scan axes. The time plots
            show their projections.
            {displayed.points.some((point) => point.calculatedAcrossScan) &&
              " Open markers use a calculated across-scan position and show only the along-scan uncertainty."}
          </Typography>
        )}
        {displayed.totalPoints > displayed.points.length && (
          <Typography variant="body2" color="text.secondary">
            Showing {displayed.points.length.toLocaleString()} of{" "}
            {displayed.totalPoints.toLocaleString()} epochs.
          </Typography>
        )}
        {displayed.model && (
          <FormControlLabel
            control={
              <Checkbox
                checked={showModel}
                onChange={(_, checked) => setShowModel(checked)}
              />
            }
            label={
              displayed.model.name
                ? `Show best-fit model (${displayed.model.name})`
                : "Show best-fit model"
            }
          />
        )}
        {expanded && (
          <Grid container spacing={2} sx={{ mt: 1 }}>
            {VIEWS.map((view) => (
              <AstrometryPlot
                key={`${displayed.id}-${view}`}
                series={displayed}
                view={view}
                showModel={showModel}
              />
            ))}
          </Grid>
        )}
      </AccordionDetails>
    </Accordion>
  );
}
