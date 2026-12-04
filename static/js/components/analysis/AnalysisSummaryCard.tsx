import { Link as RouterLink } from "react-router-dom";

import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";
import { makeStyles } from "tss-react/mui";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import ScoreTiles from "../broker/boom/ScoreTiles";
import { meterPosition } from "./summaryCard";
import type { CardBlock, Level, SummaryCard } from "./summaryCard";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const useStyles = makeStyles()((theme) => ({
  header: {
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
    color: theme.palette.primary.dark,
  },
  alert: { marginLeft: "auto", fontWeight: 700, fontSize: "0.875rem" },
  block: { marginTop: theme.spacing(1) },
  chip: { margin: "0.1em" },
  line: { fontSize: "0.8rem" },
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
}));

const chipColor = (level: Level): any =>
  level === "default" ? "default" : level;

const Title = ({ children }: { children?: string | undefined }) =>
  children ? (
    <Typography variant="caption" color="text.secondary" component="div">
      {children}
    </Typography>
  ) : null;

// A strip that darkens from `min` to `max` at each mark, with a pointer at the value.
const Meter = ({ block }: { block: Extract<CardBlock, { type: "meter" }> }) => {
  const { classes, theme } = useStyles();
  const at = (v: number) =>
    100 * meterPosition(v, block.min, block.max, block.log);
  const tone =
    block.level === "default"
      ? theme.palette.primary.main
      : theme.palette[block.level].main;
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

interface AnalysisSummaryCardProps {
  card: SummaryCard;
  analysis: any;
  // Link to the analysis page; left out on that page itself.
  detailsUrl?: string;
}

// Renders the `summary_card` block of an analysis, whatever service produced it.
const AnalysisSummaryCard = ({
  card,
  analysis,
  detailsUrl,
}: AnalysisSummaryCardProps) => {
  const { classes } = useStyles();
  const p = card.prediction;

  const renderBlock = (block: CardBlock) => {
    switch (block.type) {
      case "scores":
        return <ScoreTiles label={block.title ?? ""} scores={block.scores} />;
      case "flags":
        return block.items.map((item) => (
          <Tooltip key={item.label} title={item.hint ?? ""}>
            <Chip
              label={item.label}
              size="small"
              color={chipColor(item.level)}
              variant={item.level === "default" ? "outlined" : "filled"}
              className={classes.chip}
            />
          </Tooltip>
        ));
      case "meter":
        return <Meter block={block} />;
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
                : `${block.level}.main`
            }
          >
            {block.text}
          </Typography>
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
                card.alert.level === "default"
                  ? "text.primary"
                  : `${card.alert.level}.main`
              }
            >
              {card.alert.text}
            </Typography>
          )}
        </div>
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
        {column(card.blocks)}
      </CardContent>
    </Card>
  );
};

export default AnalysisSummaryCard;
