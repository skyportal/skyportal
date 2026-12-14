import { useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Collapse from "@mui/material/Collapse";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";
import { makeStyles } from "tss-react/mui";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import ScoreTiles from "../broker/boom/ScoreTiles";
import CollapseToggle from "./CollapseToggle";
import SummaryCurves from "./SummaryCurves";
import { meterPosition, REPORT_BLOCKS } from "./summaryCard";
import type { CardBlock, Level, SummaryCard } from "./summaryCard";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const useStyles = makeStyles()((theme) => ({
  top: { display: "flex", alignItems: "flex-start", gap: theme.spacing(1) },
  header: {
    flex: 1,
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: theme.spacing(1),
  },
  // The service name leads the card, so a stack of cards reads as a list of models.
  card: { borderLeft: `4px solid ${theme.palette.primary.main}` },
  title: {
    fontWeight: 700,
    fontSize: "1.1rem",
    color:
      theme.palette.mode === "dark"
        ? theme.palette.primary.light
        : theme.palette.primary.dark,
  },
  alert: { marginLeft: "auto", fontWeight: 700, fontSize: "0.875rem" },
  block: { marginTop: theme.spacing(1) },
  chip: { margin: "0.1em" },
  line: { fontSize: "0.8rem" },
  // Data panel on the left, the other panels in a column on the right.
  report: {
    display: "grid",
    gridTemplateColumns: "minmax(0, 1.55fr) minmax(0, 1fr)",
    gap: theme.spacing(3),
    marginTop: theme.spacing(1),
    [theme.breakpoints.down("md")]: { gridTemplateColumns: "minmax(0, 1fr)" },
  },
  table: {
    fontSize: "0.8rem",
    borderCollapse: "collapse",
    "& td, & th": {
      padding: theme.spacing(0.1, 1.5, 0.1, 0),
      textAlign: "left",
    },
    "& th": { fontWeight: 600, color: theme.palette.text.secondary },
  },
  track: {
    position: "relative",
    height: "1.5rem",
    margin: theme.spacing(0.5, 0, 0.5),
    border: `1px solid ${theme.palette.divider}`,
    overflow: "hidden",
  },
  band: { position: "absolute", top: 0, height: "100%" },
  bandLabel: {
    position: "absolute",
    top: "0.1rem",
    paddingLeft: "0.2rem",
    fontSize: "0.65rem",
    whiteSpace: "nowrap",
  },
  marker: {
    position: "absolute",
    bottom: 0,
    width: 0,
    height: 0,
    marginLeft: "-0.4rem",
    borderLeft: "0.4rem solid transparent",
    borderRight: "0.4rem solid transparent",
    borderTop: `0.7rem solid ${theme.palette.text.primary}`,
  },
  bars: {
    display: "grid",
    gridTemplateColumns: "max-content minmax(0, 1fr)",
    columnGap: theme.spacing(1),
    rowGap: "0.2rem",
    alignItems: "center",
    fontSize: "0.8rem",
    // A report with no data panel spans the card; bars that long are hard to compare.
    maxWidth: "34rem",
  },
  barName: { textAlign: "right", fontWeight: 700 },
  barLine: { display: "flex", alignItems: "center", gap: "0.3rem" },
  bar: { height: "0.9rem", minWidth: 1 },
  heatmap: {
    display: "grid",
    gap: 1,
    alignItems: "stretch",
    fontSize: "0.75rem",
    maxWidth: "100%",
  },
  cell: {
    minHeight: "1.6rem",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    overflow: "hidden",
  },
  rowName: {
    textAlign: "right",
    paddingRight: theme.spacing(1),
    fontWeight: 700,
    whiteSpace: "nowrap",
  },
  columnName: {
    textAlign: "center",
    color: theme.palette.text.secondary,
    fontSize: "0.7rem",
    overflow: "visible",
    whiteSpace: "nowrap",
  },
  plot: { maxWidth: "100%", marginTop: theme.spacing(0.5) },
}));

// Palette of a level. `info` takes the primary colour: the info colour of the
// theme is close to its background.
const palette = (level: Exclude<Level, "default">) =>
  level === "info" ? "primary" : level;

const chipColor = (level: Level): any =>
  level === "default" ? "default" : palette(level);

const Title = ({ children }: { children?: string | undefined }) =>
  children ? (
    <Typography
      variant="caption"
      color="text.secondary"
      component="div"
      sx={{ fontWeight: 700 }}
    >
      {children}
    </Typography>
  ) : null;

// A strip that darkens from `min` to `max` at each mark, with a pointer at the value.
const Meter = ({ block }: { block: Extract<CardBlock, { type: "meter" }> }) => {
  const { classes, theme } = useStyles();
  const at = (v: number) =>
    100 * meterPosition(v, block.min, block.max, block.log);
  const tone =
    block.color ??
    (block.level === "default"
      ? theme.palette.primary.main
      : theme.palette[palette(block.level)].main);
  const marks = [...block.marks].sort((a, b) => at(a.value) - at(b.value));
  // The strip is for an alarm; a quiet value takes one line.
  if (block.level === "default" || block.level === "success")
    return (
      <Typography className={classes.line} color="text.secondary">
        {[block.title, block.caption ?? "no alarm"].filter(Boolean).join(": ")}
      </Typography>
    );
  return (
    <div>
      <Title>{block.title}</Title>
      <div className={classes.track}>
        {marks.map((m, i) => {
          const shade = (0.85 * (i + 1)) / marks.length;
          return (
            <span
              key={`${m.value}_${m.label}`}
              className={classes.band}
              style={{
                left: `${at(m.value)}%`,
                right: 0,
                backgroundColor: alpha(tone, 0.85 / marks.length),
              }}
            >
              <span
                className={classes.bandLabel}
                style={{
                  color:
                    shade > 0.6
                      ? theme.palette.getContrastText(tone)
                      : theme.palette.text.primary,
                }}
              >
                {m.label}
              </span>
            </span>
          );
        })}
        <span
          className={classes.marker}
          style={{ left: `${at(block.value)}%` }}
        />
      </div>
      {block.caption && (
        <Typography className={classes.line} color="text.secondary">
          {block.caption}
        </Typography>
      )}
    </div>
  );
};

const Bars = ({ block }: { block: Extract<CardBlock, { type: "bars" }> }) => {
  const { classes, theme } = useStyles();
  return (
    <div>
      <Title>{block.title}</Title>
      <div className={classes.bars}>
        {block.items.map((item) => (
          <div key={item.name} style={{ display: "contents" }}>
            <span className={classes.barName}>
              {item.name.replace(/_/g, " ")}
            </span>
            <span className={classes.barLine}>
              <span
                className={classes.bar}
                style={{
                  width: `${Math.min(100, (100 * item.value) / block.max) * 0.85}%`,
                  backgroundColor: alpha(
                    theme.palette.primary.main,
                    item.highlight ? 1 : 0.45,
                  ),
                }}
              />
              {item.value.toFixed(2)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

// Probabilities read best as percentages; other values stay as sent.
const shown = (v: number, max: number) =>
  max === 1 ? (v >= 0.005 ? `${Math.round(100 * v)}%` : "") : v;

const Heatmap = ({
  block,
}: {
  block: Extract<CardBlock, { type: "heatmap" }>;
}) => {
  const { classes, theme } = useStyles();
  const n = block.columns.length;
  const tone =
    block.color ??
    theme.palette[block.level === "default" ? "primary" : palette(block.level)]
      .main;
  // Few enough column names to stay readable.
  const every = Math.ceil(n / 8);
  return (
    <div>
      <Title>{block.title}</Title>
      <div
        className={classes.heatmap}
        style={{
          width: n > 24 ? "100%" : "fit-content",
          // Cells keep a readable width when the report spans the card.
          gridTemplateColumns: `max-content repeat(${n}, minmax(0, ${n > 24 ? "1fr" : "3.2rem"}))`,
        }}
      >
        {block.rows.map((name, r) => (
          <div key={`row_${r}`} style={{ display: "contents" }}>
            <span className={`${classes.cell} ${classes.rowName}`}>
              {name.replace(/_/g, " ")}
            </span>
            {(block.values[r] ?? []).map((v, c) => {
              const share = v === null ? 0 : Math.min(1, v / block.max);
              const label = block.labels?.[r]?.[c];
              return (
                <Tooltip
                  key={`cell_${r}_${c}`}
                  title={
                    v === null
                      ? ""
                      : `${name}, ${block.columns[c]}: ${label ?? (shown(v, block.max) || v)}`
                  }
                >
                  <span
                    className={classes.cell}
                    style={{
                      // A faint floor keeps empty cells visible as a grid.
                      backgroundColor: alpha(tone, 0.06 + 0.94 * share),
                      color:
                        share > 0.6
                          ? theme.palette.getContrastText(tone)
                          : theme.palette.text.primary,
                    }}
                  >
                    {label ??
                      (block.showValues && v ? shown(v, block.max) : "")}
                  </span>
                </Tooltip>
              );
            })}
          </div>
        ))}
        <span />
        {block.columns.map((name, c) => (
          <span key={`col_${c}`} className={classes.columnName}>
            {n <= 8 || c % every === 0 ? name : ""}
          </span>
        ))}
      </div>
      {block.xLabel && (
        <Typography
          className={classes.line}
          color="text.secondary"
          align="center"
        >
          {block.xLabel}
        </Typography>
      )}
    </div>
  );
};

interface AnalysisSummaryCardProps {
  card: SummaryCard;
  analysis: any;
  analysisResourceType?: string;
  // Link to the analysis page; left out on that page itself.
  detailsUrl?: string;
  // Whether the report (data panel, bars, heatmap, figures) starts open.
  defaultOpen?: boolean;
}

// Renders the `summary_card` block of an analysis, whatever service produced it.
const AnalysisSummaryCard = ({
  card,
  analysis,
  analysisResourceType = "obj",
  detailsUrl,
  defaultOpen = false,
}: AnalysisSummaryCardProps) => {
  const { classes, theme } = useStyles();
  const [open, setOpen] = useState(defaultOpen);
  const [expanded, setExpanded] = useState(true);
  const p = card.prediction;
  const hasReport = card.blocks.some((b) => REPORT_BLOCKS.includes(b.type));
  const blocks = card.blocks.filter(
    (b) => open || !REPORT_BLOCKS.includes(b.type),
  );
  const main = blocks.filter((b) => b.type === "curves");
  const side = blocks.filter((b) => b.type !== "curves");
  // A fit on extinction-corrected photometry sits above the observed points.
  const dereddened = [true, 1, "true", "True", "1"].includes(
    analysis.analysis_parameters?.correct_extinction,
  );

  const renderBlock = (block: CardBlock) => {
    switch (block.type) {
      case "scores":
        return (
          <>
            <Title>{block.title}</Title>
            <ScoreTiles
              label=""
              scores={block.scores.map((s) => ({
                ...s,
                name: s.name.replace(/_/g, " "),
              }))}
            />
          </>
        );
      case "flags":
        return block.items.map((item) => (
          <Tooltip key={item.label} title={item.hint ?? ""}>
            <Chip
              label={item.label}
              size="small"
              color={chipColor(item.level)}
              variant={item.level === "default" ? "outlined" : "filled"}
              className={classes.chip}
              sx={
                item.color && item.level !== "default"
                  ? {
                      bgcolor: item.color,
                      color: theme.palette.getContrastText(item.color),
                    }
                  : undefined
              }
            />
          </Tooltip>
        ));
      case "meter":
        return <Meter block={block} />;
      case "bars":
        return <Bars block={block} />;
      case "heatmap":
        return <Heatmap block={block} />;
      case "curves":
        return (
          <>
            <Title>{block.title}</Title>
            <SummaryCurves
              block={block}
              objId={
                analysisResourceType === "obj" ? analysis.obj_id : undefined
              }
            />
            {block.overlay === "photometry" && dereddened && (
              <Typography className={classes.line}>
                Model fitted to extinction-corrected photometry; the points are
                as observed.
              </Typography>
            )}
            {block.note && (
              <Typography className={classes.line}>{block.note}</Typography>
            )}
          </>
        );
      case "table":
        return (
          <>
            <Title>{block.title}</Title>
            <table className={classes.table}>
              {block.columns.length > 0 && (
                <thead>
                  <tr>
                    {block.columns.map((c, j) => (
                      <th key={`col_${j}`}>{c}</th>
                    ))}
                  </tr>
                </thead>
              )}
              <tbody>
                {block.rows.map((row, r) => (
                  <tr key={`row_${r}`}>
                    {row.map((cell, j) => (
                      <td key={`cell_${r}_${j}`}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        );
      case "text":
        return (
          <Typography
            className={classes.line}
            color={
              block.level === "default"
                ? "text.secondary"
                : `${palette(block.level)}.main`
            }
          >
            {block.text}
          </Typography>
        );
      case "plot":
        return (
          <img
            src={`/api/${analysisResourceType}/analysis/${analysis.id}/plots/${block.index}`}
            alt={block.caption ?? `${card.title} figure`}
            title={block.caption}
            className={classes.plot}
            loading="lazy"
          />
        );
      default:
        return null;
    }
  };
  const column = (list: CardBlock[]) => (
    <div>
      {list.map((block, i) => (
        <div key={`${block.type}_${i}`} className={classes.block}>
          {renderBlock(block)}
        </div>
      ))}
    </div>
  );

  return (
    <Card
      variant="outlined"
      className={classes.card}
      data-testid={`summary-card-${analysis.id}`}
    >
      <CardContent>
        <div className={classes.top}>
          <div className={classes.header}>
            <Typography className={classes.title}>{card.title}</Typography>
            {p?.label && (
              <Chip
                label={`${p.label.replace(/_/g, " ")}${
                  typeof p.probability === "number"
                    ? ` ${(100 * p.probability).toFixed(0)}%`
                    : ""
                }`}
                color="primary"
                size="small"
              />
            )}
            {p && !p.label && (
              <Chip label="No class" size="small" variant="outlined" />
            )}
            <Typography variant="body2" color="text.secondary">
              {[
                card.subtitle,
                analysis.created_at && dayjs.utc(analysis.created_at).fromNow(),
              ]
                .filter(Boolean)
                .join(" · ")}
            </Typography>
            {detailsUrl && (
              <Link component={RouterLink} to={detailsUrl} variant="body2">
                Details
              </Link>
            )}
            {card.alert && (
              <Typography
                className={classes.alert}
                color={
                  card.alert.color ??
                  (card.alert.level === "default"
                    ? "text.primary"
                    : `${palette(card.alert.level)}.main`)
                }
              >
                {card.alert.text}
              </Typography>
            )}
          </div>
          <CollapseToggle
            open={expanded}
            onToggle={() => setExpanded(!expanded)}
            label={card.title}
            testId={`summary-card-toggle-${analysis.id}`}
          />
        </div>
        <Collapse in={expanded}>
          {p?.set && p.set.length > 0 && (
            <div className={`${classes.block} ${classes.line}`}>
              <b>
                {typeof p.coverage === "number"
                  ? `${Math.round(100 * p.coverage)}% prediction set`
                  : "Prediction set"}
              </b>
              :{" "}
              {p.set.map((c) => (
                <Chip
                  key={`set_${c}`}
                  label={c.replace(/_/g, " ")}
                  size="small"
                  variant="outlined"
                  className={classes.chip}
                />
              ))}
            </div>
          )}
          {p?.note && (
            <Typography className={classes.line} color="text.secondary">
              {p.note}
            </Typography>
          )}
          {main.length > 0 ? (
            <div className={classes.report}>
              {column(main)}
              {column(side)}
            </div>
          ) : (
            column(side)
          )}
          {hasReport && (
            <Button size="small" onClick={() => setOpen(!open)}>
              {open ? "Hide report" : "Show report"}
            </Button>
          )}
        </Collapse>
      </CardContent>
    </Card>
  );
};

export default AnalysisSummaryCard;
