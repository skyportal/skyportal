import { useMemo, useState } from "react";
import type { MouseEvent, ReactNode } from "react";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";
import ReactJson from "react-json-view";
import { useTheme } from "@mui/material/styles";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AnalyticsIcon from "@mui/icons-material/Analytics";
import CloseIcon from "@mui/icons-material/Close";
import TrendingDownIcon from "@mui/icons-material/TrendingDown";
import TrendingUpIcon from "@mui/icons-material/TrendingUp";

import type { components } from "../../types/api";
import { useGetConfigQuery } from "../../ducks/config";
import { useFetchSourcePhotometryQuery } from "../../ducks/photometry";
import { mjd_to_utc } from "../../units";
import { BASE_LAYOUT, plotAxisTheme, plotCanvasTheme } from "../../utils";
import { SLOAN_LIKE } from "../plot/PhotometryPlot";

const Plot: any = createPlotlyComponent(Plotly);

type PhotStat = Partial<components["schemas"]["PhotStat"]>;
type PerFilterKey = {
  [K in keyof PhotStat]-?: K extends `${string}_per_filter` ? K : never;
}[keyof PhotStat];
type FilterColors = Record<string, [number, number, number]>;

interface DisplayPhotStatsProps {
  photstats?: PhotStat;
}

const isNum = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v);

const Empty = () => (
  <Box component="span" sx={{ color: "text.disabled" }}>
    —
  </Box>
);

const fmtMag = (v: unknown) => (isNum(v) ? v.toFixed(2) : <Empty />);
const fmtMjd = (v: unknown) => (isNum(v) ? v.toFixed(4) : <Empty />);
const utcDate = (mjd: number) =>
  `${mjd_to_utc(mjd).replace("T", " ").slice(0, 16)} UTC`;
const fmtDays = (d: number) =>
  d < 1 ? `${(d * 24).toFixed(1)} h` : `${d.toFixed(d < 10 ? 2 : 1)} d`;

const filterRgb = (colors: FilterColors, filter?: string | null) => {
  const c = filter ? colors[filter] : undefined;
  return c ? `rgb(${c.join(",")})` : "#9e9e9e";
};

const FilterDot = ({ color }: { color: string }) => (
  <Box
    component="span"
    sx={{
      display: "inline-block",
      width: 10,
      height: 10,
      borderRadius: "50%",
      flexShrink: 0,
      bgcolor: color,
    }}
  />
);

const FilterLabel = ({
  filter,
  colors,
}: {
  filter: string;
  colors: FilterColors;
}) => (
  <Box
    component="span"
    sx={{ display: "inline-flex", alignItems: "center", gap: 0.75 }}
  >
    <FilterDot color={filterRgb(colors, filter)} />
    {filter}
  </Box>
);

const SectionTitle = ({ children }: { children: ReactNode }) => (
  <Typography
    variant="subtitle2"
    color="text.secondary"
    sx={{ mb: 1.5, fontWeight: 600 }}
  >
    {children}
  </Typography>
);

const Kpi = ({
  label,
  value,
  unit,
  sub,
  icon,
}: {
  label: string;
  value: ReactNode;
  unit?: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
}) => (
  <Box sx={{ p: 2, borderRadius: 2, bgcolor: "action.hover", minWidth: 0 }}>
    <Typography variant="caption" color="text.secondary">
      {label}
    </Typography>
    <Box sx={{ display: "flex", alignItems: "baseline", gap: 0.75, mt: 0.25 }}>
      <Typography sx={{ fontSize: "1.6rem", fontWeight: 600, lineHeight: 1.2 }}>
        {value}
      </Typography>
      {unit && (
        <Typography variant="body2" color="text.secondary" noWrap>
          {unit}
        </Typography>
      )}
      {icon && <Box sx={{ alignSelf: "center", display: "flex" }}>{icon}</Box>}
    </Box>
    {sub && (
      <Box sx={{ mt: 0.75, typography: "caption", color: "text.secondary" }}>
        {sub}
      </Box>
    )}
  </Box>
);

const RateKpi = ({ label, rate }: { label: string; rate: unknown }) => {
  if (!isNum(rate)) return <Kpi label={label} value={<Empty />} />;
  // PhotStat rates are minus the magnitude change per day: positive is brightening.
  const brightening = rate > 0;
  const fading = rate < 0;
  return (
    <Kpi
      label={label}
      value={`${brightening ? "+" : ""}${rate.toFixed(3)}`}
      unit="mag/d"
      icon={
        (brightening && <TrendingUpIcon fontSize="small" color="success" />) ||
        (fading && <TrendingDownIcon fontSize="small" color="warning" />)
      }
      sub={(brightening && "Brightening") || (fading && "Fading") || "Flat"}
    />
  );
};

// PhotStat has no peak filter; take the filter whose own peak is the global one.
const peakFilter = (s: PhotStat) =>
  Object.entries(s.peak_mag_per_filter ?? {}).find(
    ([, v]) => v === s.peak_mag_global,
  )?.[0];

interface TimelineEvent {
  labels: string[];
  mjd: number;
  mag?: number | null | undefined;
  filter?: string | null | undefined;
  detection: boolean;
}

// Key epochs left to right, with the time elapsed between them.
const Timeline = ({ s, colors }: { s: PhotStat; colors: FilterColors }) => {
  const candidates = [
    {
      label: "Last non-detection",
      mjd: s.last_non_detection_mjd,
      detection: false,
    },
    {
      label: "First detection",
      mjd: s.first_detected_mjd,
      mag: s.first_detected_mag,
      filter: s.first_detected_filter,
      detection: true,
    },
    {
      label: "Peak",
      mjd: s.peak_mjd_global,
      mag: s.peak_mag_global,
      filter: peakFilter(s),
      detection: true,
    },
    {
      label: "Last detection",
      mjd: s.last_detected_mjd,
      mag: s.last_detected_mag,
      filter: s.last_detected_filter,
      detection: true,
    },
    { label: "Latest observation", mjd: s.recent_obs_mjd, detection: false },
  ];
  const events: TimelineEvent[] = [];
  candidates
    .flatMap(({ mjd, ...rest }) => (isNum(mjd) ? [{ ...rest, mjd }] : []))
    .sort((a, b) => a.mjd - b.mjd)
    .forEach(({ label, ...e }) => {
      const prev = events[events.length - 1];
      if (prev && Math.abs(prev.mjd - e.mjd) < 1e-6) {
        prev.labels.push(label);
        prev.mag ??= e.mag;
        prev.filter ??= e.filter;
        prev.detection ||= e.detection;
      } else {
        events.push({ ...e, labels: [label] });
      }
    });

  if (!events.length) {
    return (
      <Typography variant="body2" color="text.secondary">
        No observations yet.
      </Typography>
    );
  }

  return (
    <Box sx={{ overflowX: "auto", pt: 2.5, pb: 1 }}>
      <Box
        sx={{
          display: "grid",
          // The last node has no connector, so size its column to its text.
          gridTemplateColumns:
            events.length > 1
              ? `repeat(${events.length - 1}, minmax(130px, 1fr)) max-content`
              : "max-content",
        }}
      >
        {events.map((e, i) => {
          const color = e.detection
            ? filterRgb(colors, e.filter)
            : "text.disabled";
          const next = events[i + 1];
          return (
            <Box key={e.mjd} sx={{ pr: 1 }}>
              <Box sx={{ display: "flex", alignItems: "center", height: 16 }}>
                <Box
                  sx={{
                    width: 14,
                    height: 14,
                    borderRadius: "50%",
                    border: 3,
                    borderColor: color,
                    bgcolor: e.detection ? color : "background.paper",
                    flexShrink: 0,
                  }}
                />
                {next && (
                  <Box
                    sx={{
                      flex: 1,
                      height: 2,
                      bgcolor: "divider",
                      position: "relative",
                      ml: 0.5,
                      mr: -0.5,
                    }}
                  >
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      sx={{
                        position: "absolute",
                        bottom: 4,
                        left: "50%",
                        transform: "translateX(-50%)",
                        whiteSpace: "nowrap",
                      }}
                    >
                      +{fmtDays(next.mjd - e.mjd)}
                    </Typography>
                  </Box>
                )}
              </Box>
              <Typography
                variant="caption"
                color="text.secondary"
                component="div"
                sx={{ mt: 1, lineHeight: 1.3 }}
              >
                {e.labels.join(" · ")}
              </Typography>
              {isNum(e.mag) && (
                <Typography sx={{ fontWeight: 600, mt: 0.25 }}>
                  {e.mag.toFixed(2)}
                  {e.filter && (
                    <Typography
                      component="span"
                      variant="caption"
                      color="text.secondary"
                      sx={{ ml: 0.5 }}
                    >
                      {e.filter}
                    </Typography>
                  )}
                </Typography>
              )}
              <Tooltip
                title={`MJD ${e.mjd.toFixed(5)}`}
                placement="bottom-start"
              >
                <Typography
                  variant="caption"
                  color="text.secondary"
                  component="div"
                  sx={{ fontVariantNumeric: "tabular-nums" }}
                >
                  {utcDate(e.mjd)}
                </Typography>
              </Tooltip>
            </Box>
          );
        })}
      </Box>
    </Box>
  );
};

const DetailRow = ({ label, value }: { label: string; value: ReactNode }) => (
  <Box
    sx={{
      display: "flex",
      justifyContent: "space-between",
      gap: 2,
      py: 1,
      borderBottom: 1,
      borderColor: "divider",
    }}
  >
    <Typography variant="body2" color="text.secondary">
      {label}
    </Typography>
    <Typography
      variant="body2"
      sx={{ fontWeight: 500, fontVariantNumeric: "tabular-nums" }}
    >
      {value}
    </Typography>
  </Box>
);

const Overview = ({ s, colors }: { s: PhotStat; colors: FilterColors }) => {
  const nObs = s.num_obs_global ?? 0;
  const nDet = s.num_det_global ?? 0;
  const nPre = s.predetection_mjds?.length ?? 0;

  const nonForced = (which: "first" | "last") => {
    const mjd = s[`${which}_detected_no_forced_phot_mjd`];
    if (!isNum(mjd)) return <Empty />;
    const mag = s[`${which}_detected_no_forced_phot_mag`];
    const filter = s[`${which}_detected_no_forced_phot_filter`] ?? "";
    return `${isNum(mag) ? mag.toFixed(2) : "—"} ${filter} · ${utcDate(mjd)}`;
  };
  const forcedDiffers =
    s.num_det_no_forced_phot_global !== s.num_det_global ||
    s.first_detected_no_forced_phot_mjd !== s.first_detected_mjd;

  return (
    <>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "repeat(2, 1fr)", md: "repeat(4, 1fr)" },
          gap: 1.5,
          mb: 4,
        }}
      >
        <Kpi
          label="Detections"
          value={nDet}
          unit={`of ${nObs} obs`}
          sub={
            <LinearProgress
              variant="determinate"
              value={nObs ? (100 * nDet) / nObs : 0}
              sx={{ height: 4, borderRadius: 2, mt: 1 }}
            />
          }
        />
        <Kpi
          label="Peak magnitude"
          value={fmtMag(s.peak_mag_global)}
          unit={peakFilter(s)}
          sub={isNum(s.peak_mjd_global) && utcDate(s.peak_mjd_global)}
        />
        <RateKpi label="Rise rate" rate={s.rise_rate} />
        <RateKpi label="Fading rate" rate={s.decay_rate} />
      </Box>

      <SectionTitle>Timeline</SectionTitle>
      <Box sx={{ mb: 4 }}>
        <Timeline s={s} colors={colors} />
      </Box>

      <SectionTitle>Summary</SectionTitle>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" },
          columnGap: 4,
        }}
      >
        <DetailRow label="Mean magnitude" value={fmtMag(s.mean_mag_global)} />
        <DetailRow label="Magnitude RMS" value={fmtMag(s.mag_rms_global)} />
        <DetailRow
          label="Faintest magnitude"
          value={fmtMag(s.faintest_mag_global)}
        />
        <DetailRow
          label="Deepest limit"
          value={fmtMag(s.deepest_limit_global)}
        />
        <DetailRow
          label="Last limit → first detection"
          value={
            isNum(s.time_to_non_detection) ? (
              fmtDays(s.time_to_non_detection)
            ) : (
              <Empty />
            )
          }
        />
        <DetailRow label="Pre-detection limits" value={nPre} />
        {forcedDiffers && (
          <>
            <DetailRow
              label="Detections excl. forced phot"
              value={s.num_det_no_forced_phot_global ?? 0}
            />
            <DetailRow
              label="First excl. forced phot"
              value={nonForced("first")}
            />
            <DetailRow
              label="Last excl. forced phot"
              value={nonForced("last")}
            />
          </>
        )}
      </Box>
    </>
  );
};

const PER_FILTER_COLUMNS: [PerFilterKey, string, (v: unknown) => ReactNode][] =
  [
    ["num_obs_per_filter", "Obs", (v) => (isNum(v) ? v : 0)],
    ["num_det_per_filter", "Det", (v) => (isNum(v) ? v : 0)],
    ["peak_mag_per_filter", "Peak", fmtMag],
    ["peak_mjd_per_filter", "Peak MJD", fmtMjd],
    ["mean_mag_per_filter", "Mean", fmtMag],
    ["faintest_mag_per_filter", "Faintest", fmtMag],
    ["deepest_limit_per_filter", "Deepest limit", fmtMag],
    ["mag_rms_per_filter", "RMS", fmtMag],
  ];

const PerFilter = ({
  s,
  filters,
  colors,
}: {
  s: PhotStat;
  filters: string[];
  colors: FilterColors;
}) => {
  const peaks = filters.map((f) => s.peak_mag_per_filter?.[f]).filter(isNum);
  const brightest = peaks.length ? Math.min(...peaks) : null;
  return (
    <Box sx={{ overflowX: "auto" }}>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Filter</TableCell>
            {PER_FILTER_COLUMNS.map(([key, label]) => (
              <TableCell key={key} align="right">
                {label}
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {filters.map((filter) => (
            <TableRow key={filter} hover>
              <TableCell sx={{ fontWeight: 500, whiteSpace: "nowrap" }}>
                <FilterLabel filter={filter} colors={colors} />
              </TableCell>
              {PER_FILTER_COLUMNS.map(([key, , fmt]) => {
                const v = s[key]?.[filter];
                const isBrightest =
                  key === "peak_mag_per_filter" && v === brightest;
                return (
                  <TableCell
                    key={key}
                    align="right"
                    sx={{
                      fontVariantNumeric: "tabular-nums",
                      ...(isBrightest && {
                        color: "primary.main",
                        fontWeight: 600,
                      }),
                    }}
                  >
                    {fmt(v)}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Box>
  );
};

// Standard colour indices, bluer band first.
const COLOR_INDICES: [string, string][] = [
  ["u", "g"],
  ["g", "r"],
  ["g", "i"],
  ["r", "i"],
  ["i", "z"],
  ["z", "y"],
];
const COLOR_TRACE_COLORS: Record<string, string> = {
  "u-g": "#7e57c2",
  "g-r": "#2e7d32",
  "g-i": "#1e88e5",
  "r-i": "#e53935",
  "i-z": "#8d6e63",
  "z-y": "#546e7a",
};
const MAX_DT_OPTIONS_HOURS = [0.5, 1, 3];
const MARKERS = ["circle", "square", "diamond", "triangle-up", "cross"];

interface ColorPoint {
  mjd: number;
  color: number;
  err: number | null;
  dtHours: number;
}

// Colours only from detections taken by the same instrument in the same filter
// system, paired one-to-one with the closest partner within maxDtHours.
const computeColors = (photometry: any[], maxDtHours: number) => {
  const groups: Record<string, Record<string, any[]>> = {};
  photometry.forEach((p) => {
    if (!isNum(p.mag) || !isNum(p.mjd)) return;
    const filter = String(p.filter ?? "").toLowerCase();
    const band = filter.match(SLOAN_LIKE)?.[1];
    if (!band) return;
    const system = filter.replace(/[ugrizy]\d?$/, "");
    const key = `${p.instrument_name ?? p.instrument_id}|${system}`;
    ((groups[key] ??= {})[band] ??= []).push(p);
  });

  const series: {
    name: string;
    index: string;
    instrument: string;
    points: ColorPoint[];
  }[] = [];
  Object.entries(groups).forEach(([key, bands]) => {
    const instrument = key.split("|")[0] ?? "";
    COLOR_INDICES.forEach(([a, b]) => {
      const pa = bands[a];
      const pb = bands[b];
      if (!pa || !pb) return;
      const sortedB = [...pb].sort((u, v) => u.mjd - v.mjd);
      const windowDays = maxDtHours / 24;
      const candidates: [number, any, any][] = [];
      pa.forEach((x) => {
        // First b point at or after x.mjd - window, by binary search.
        let lo = 0;
        let hi = sortedB.length;
        while (lo < hi) {
          const mid = (lo + hi) >> 1;
          if (sortedB[mid].mjd < x.mjd - windowDays) lo = mid + 1;
          else hi = mid;
        }
        for (let k = lo; k < sortedB.length; k += 1) {
          const y = sortedB[k];
          if (y.mjd > x.mjd + windowDays) break;
          candidates.push([Math.abs(x.mjd - y.mjd) * 24, x, y]);
        }
      });
      candidates.sort((u, v) => u[0] - v[0]);
      const used = new Set<any>();
      const points: ColorPoint[] = [];
      candidates.forEach(([dtHours, x, y]) => {
        if (used.has(x) || used.has(y)) return;
        used.add(x);
        used.add(y);
        points.push({
          mjd: (x.mjd + y.mjd) / 2,
          color: x.mag - y.mag,
          err:
            isNum(x.magerr) && isNum(y.magerr)
              ? Math.hypot(x.magerr, y.magerr)
              : null,
          dtHours,
        });
      });
      if (points.length) {
        points.sort((u, v) => u.mjd - v.mjd);
        series.push({
          name: `${a}−${b}`,
          index: `${a}-${b}`,
          instrument,
          points,
        });
      }
    });
  });
  return series;
};

const ColorCurve = ({ objId }: { objId: string }) => {
  const theme = useTheme();
  const [maxDtHours, setMaxDtHours] = useState(1);
  const {
    data: photometry,
    isFetching,
    isError,
  } = useFetchSourcePhotometryQuery({ id: objId });
  const series = useMemo(
    () => computeColors(photometry ?? [], maxDtHours),
    [photometry, maxDtHours],
  );
  const instruments = Array.from(new Set(series.map((s) => s.instrument)));
  // One panel per colour index, top to bottom in COLOR_INDICES order.
  const panels = COLOR_INDICES.map(([a, b]) => `${a}-${b}`).filter((index) =>
    series.some((s) => s.index === index),
  );
  const yAxisId = (index: string) => {
    const k = panels.indexOf(index) + 1;
    return k === 1 ? "y" : `y${k}`;
  };

  const traces = series.map((s) => ({
    type: "scatter",
    mode: "markers",
    yaxis: yAxisId(s.index),
    name: instruments.length > 1 ? `${s.name} ${s.instrument}` : s.name,
    x: s.points.map((p) => p.mjd),
    y: s.points.map((p) => p.color),
    error_y: {
      type: "data",
      array: s.points.map((p) => p.err ?? 0),
      visible: true,
      thickness: 1,
      width: 0,
    },
    marker: {
      color: COLOR_TRACE_COLORS[s.index],
      symbol: MARKERS[instruments.indexOf(s.instrument) % MARKERS.length],
      size: 7,
    },
    text: s.points.map(
      (p) =>
        `<b>${s.name}</b> = ${p.color.toFixed(2)}` +
        `${p.err === null ? "" : ` ± ${p.err.toFixed(2)}`}<br>` +
        `MJD ${p.mjd.toFixed(4)} (${utcDate(p.mjd)})<br>` +
        `Δt ${
          p.dtHours < 1
            ? `${Math.round(p.dtHours * 60)} min`
            : `${p.dtHours.toFixed(1)} h`
        } · ${s.instrument}`,
    ),
    hovertemplate: "%{text}<extra></extra>",
  }));

  const axis = {
    ...BASE_LAYOUT,
    ...plotAxisTheme(theme),
    titlefont: { size: 13 },
    tickfont: { size: 12 },
  };
  const PANEL_HEIGHT = 110;
  const GAP = 0.02;
  const n = panels.length;
  const panelSpan = (1 - GAP * (n - 1)) / n;
  const yAxes = Object.fromEntries(
    panels.map((index, i) => {
      const top = 1 - i * (panelSpan + GAP);
      const name = i === 0 ? "yaxis" : `yaxis${i + 1}`;
      return [
        name,
        {
          ...axis,
          nticks: 4,
          zeroline: true,
          zerolinecolor: theme.palette.text.secondary,
          zerolinewidth: 1,
          domain: [top - panelSpan, top],
          title: { text: index.replace("-", "−") },
          anchor: "x",
        },
      ];
    }),
  );
  const layout = {
    ...plotCanvasTheme(theme),
    autosize: true,
    height: n * PANEL_HEIGHT + 60 + (instruments.length > 1 ? 30 : 0),
    margin: { l: 60, r: 20, t: instruments.length > 1 ? 40 : 10, b: 50 },
    xaxis: {
      ...axis,
      title: { text: "MJD" },
      tickformat: "d",
      anchor: yAxisId(panels[n - 1] ?? ""),
    },
    ...yAxes,
    showlegend: instruments.length > 1,
    legend: { orientation: "h", y: 1, yanchor: "bottom", x: 0 },
    hovermode: "closest",
  };

  return (
    <>
      <Box
        sx={{
          display: "flex",
          justifyContent: "flex-end",
          alignItems: "center",
          gap: 1.5,
          mb: 1,
        }}
      >
        <Typography variant="body2" color="text.secondary">
          Max Δt between filters
        </Typography>
        <ToggleButtonGroup
          size="small"
          exclusive
          value={maxDtHours}
          onChange={(_, v) => v !== null && setMaxDtHours(v)}
        >
          {MAX_DT_OPTIONS_HOURS.map((h) => (
            <ToggleButton key={h} value={h} sx={{ px: 1.5, py: 0.25 }}>
              {h < 1 ? `${h * 60} min` : `${h} h`}
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
      </Box>
      {!photometry && isFetching && (
        <Box sx={{ display: "flex", justifyContent: "center", py: 10 }}>
          <CircularProgress size={28} />
        </Box>
      )}
      {!photometry && !isFetching && isError && (
        <Typography color="error" sx={{ py: 10, textAlign: "center" }}>
          Could not load this source&apos;s photometry.
        </Typography>
      )}
      {photometry &&
        (series.length ? (
          <Plot
            data={traces}
            layout={layout}
            config={{ displaylogo: false, responsive: true }}
            style={{ width: "100%" }}
            useResizeHandler
          />
        ) : (
          <Typography
            color="text.secondary"
            sx={{ py: 10, textAlign: "center" }}
          >
            No pairs of detections in the same instrument within{" "}
            {maxDtHours < 1 ? `${maxDtHours * 60} min` : `${maxDtHours} h`}.
          </Typography>
        ))}
    </>
  );
};

const RawJson = ({ s }: { s: PhotStat }) => {
  const dark = useTheme().palette.mode === "dark";
  return (
    <ReactJson
      src={s}
      name={false}
      collapsed={1}
      sortKeys
      displayDataTypes={false}
      theme={dark ? "monokai" : "rjv-default"}
      style={{ background: "none", fontSize: "12px", lineHeight: 1.5 }}
    />
  );
};

const PhotStatsContent = ({ s }: { s: PhotStat }) => {
  const [tab, setTab] = useState(0);
  const { data: config } = useGetConfigQuery() as { data: any };
  const colors: FilterColors = config?.bandpassesColors ?? {};
  const wavelengths: Record<string, number> =
    config?.bandpassesWavelengths ?? {};

  // Blue to red.
  const filters = Array.from(
    new Set(PER_FILTER_COLUMNS.flatMap(([key]) => Object.keys(s[key] ?? {}))),
  ).sort(
    (a, b) =>
      (wavelengths[a] ?? Infinity) - (wavelengths[b] ?? Infinity) ||
      a.localeCompare(b),
  );

  return (
    <>
      <Tabs
        value={tab}
        onChange={(_, v) => setTab(v)}
        sx={{ px: 3, borderBottom: 1, borderColor: "divider", minHeight: 40 }}
      >
        <Tab label="Overview" sx={{ minHeight: 40 }} />
        <Tab
          label={`Per filter (${filters.length})`}
          disabled={!filters.length}
          sx={{ minHeight: 40 }}
        />
        <Tab label="Colors" disabled={!s.obj_id} sx={{ minHeight: 40 }} />
        <Tab label="Raw JSON" sx={{ minHeight: 40 }} />
      </Tabs>
      <DialogContent sx={{ minHeight: 440, pt: "24px !important" }}>
        {tab === 0 && <Overview s={s} colors={colors} />}
        {tab === 1 && <PerFilter s={s} filters={filters} colors={colors} />}
        {tab === 2 && s.obj_id && <ColorCurve objId={s.obj_id} />}
        {tab === 3 && <RawJson s={s} />}
      </DialogContent>
    </>
  );
};

const DisplayPhotStats = ({ photstats = {} }: DisplayPhotStatsProps) => {
  const [dialogOpen, setDialogOpen] = useState(false);
  const open = (event: MouseEvent) => {
    event.stopPropagation();
    setDialogOpen(true);
  };
  const close = (event: any) => {
    event?.stopPropagation?.();
    setDialogOpen(false);
  };

  return (
    <>
      <Tooltip title="Photometry statistics">
        <IconButton
          size="small"
          onClick={open}
          data-testid="showPhotStatsIcon"
          sx={{ p: 0 }}
        >
          <AnalyticsIcon />
        </IconButton>
      </Tooltip>
      <Dialog
        open={dialogOpen}
        onClose={close}
        onClick={(event) => event.stopPropagation()}
        maxWidth="md"
        fullWidth
        disableEnforceFocus
        slotProps={{ paper: { sx: { borderRadius: 3 } } }}
      >
        <Box sx={{ px: 3, pt: 2.5, pb: 1.5, pr: 7, position: "relative" }}>
          <Typography
            variant="overline"
            color="text.secondary"
            sx={{ lineHeight: 1.5 }}
          >
            Photometry statistics
          </Typography>
          <Typography variant="h5" sx={{ fontWeight: 600 }}>
            {photstats.obj_id ?? "—"}
          </Typography>
          <IconButton
            aria-label="close"
            onClick={close}
            sx={{ position: "absolute", right: 12, top: 12 }}
          >
            <CloseIcon />
          </IconButton>
        </Box>
        {Object.keys(photstats).length ? (
          <PhotStatsContent s={photstats} />
        ) : (
          <DialogContent>
            <Typography color="text.secondary">
              No photometry statistics for this source yet.
            </Typography>
          </DialogContent>
        )}
      </Dialog>
    </>
  );
};

export default DisplayPhotStats;
