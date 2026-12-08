import { Link as RouterLink } from "react-router-dom";
import { useState } from "react";

import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Collapse from "@mui/material/Collapse";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import { makeStyles } from "tss-react/mui";

import CollapseToggle from "./CollapseToggle";
import type { Agreement, ModelComparison } from "./summaryCard";

const useStyles = makeStyles()((theme) => ({
  header: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: theme.spacing(1),
  },
  title: { fontWeight: 700 },
  table: {
    fontSize: "0.8rem",
    marginTop: theme.spacing(0.75),
    borderCollapse: "collapse",
    "& td, & th": {
      padding: theme.spacing(0.2, 2, 0.2, 0),
      textAlign: "left",
    },
    "& th": { fontWeight: 600, color: theme.palette.text.secondary },
  },
  odd: { color: theme.palette.warning.main, fontWeight: 700 },
  model: { fontWeight: 700 },
}));

const AGREEMENT: Record<Agreement, { label: string; color: any }> = {
  agree: { label: "Models agree", color: "success" },
  consistent: { label: "Models consistent", color: "primary" },
  disagree: { label: "Models disagree", color: "warning" },
};

const clean = (name: string) => name.replace(/_/g, " ");

// The classes that the analysis services of one source predict, side by side.
const ModelComparisonCard = ({
  comparison,
  resourceUrl,
}: {
  comparison: ModelComparison;
  resourceUrl: string;
}) => {
  const { classes } = useStyles();
  const [expanded, setExpanded] = useState(true);
  const verdict = comparison.agreement && AGREEMENT[comparison.agreement];
  return (
    <Card variant="outlined" data-testid="model-comparison-card">
      <CardContent>
        <div className={classes.header}>
          <Typography className={classes.title}>Model comparison</Typography>
          {verdict && (
            <Chip label={verdict.label} color={verdict.color} size="small" />
          )}
          <CollapseToggle
            open={expanded}
            onToggle={() => setExpanded(!expanded)}
            label="model comparison"
            testId="model-comparison-toggle"
          />
        </div>
        <Collapse in={expanded}>
          <table className={classes.table}>
            <thead>
              <tr>
                <th>Model</th>
                <th>Class</th>
                <th>Probability</th>
                <th>Prediction set</th>
              </tr>
            </thead>
            <tbody>
              {comparison.calls.map((call) => {
                const p = call.prediction;
                return (
                  <tr key={call.analysisId}>
                    <td>
                      <Link
                        component={RouterLink}
                        className={classes.model}
                        to={`${resourceUrl}/analysis/${call.analysisId}`}
                      >
                        {call.service}
                      </Link>
                    </td>
                    <td className={call.compatible ? undefined : classes.odd}>
                      {p.label ? clean(p.label) : "no class"}
                      {p.label &&
                        p.classification &&
                        p.classification !== p.label &&
                        ` (${p.classification})`}
                    </td>
                    <td>
                      {typeof p.probability === "number"
                        ? `${(100 * p.probability).toFixed(0)}%`
                        : ""}
                    </td>
                    <td>{(p.set ?? []).map(clean).join(", ")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Collapse>
      </CardContent>
    </Card>
  );
};

export default ModelComparisonCard;
