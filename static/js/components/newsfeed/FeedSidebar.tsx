import { ReactNode } from "react";
import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import Paper from "../Paper";
import { ClassificationPill } from "../widget/SourceList";
import useFeedSignals from "./useFeedSignals";
import { userLabel } from "../../utils/format";
import type {
  EarlySpotterHighlight,
  NewsFeedActivity,
  NewsFeedSignals,
} from "../../ducks/newsFeed";
import { useGetUserPublicProfileQuery } from "../../ducks/users";

const Row = ({ objId, children }: { objId: string; children: ReactNode }) => (
  <Box sx={{ display: "flex", alignItems: "center", gap: 1, py: 0.25 }}>
    <Link
      component={RouterLink}
      to={`/source/${objId}`}
      variant="body2"
      noWrap
      sx={{ minWidth: 0 }}
    >
      {objId}
    </Link>
    {children}
  </Box>
);

const Caption = ({ children }: { children: ReactNode }) => (
  <Typography
    variant="caption"
    color="textSecondary"
    noWrap
    sx={{ ml: "auto", flexShrink: 0 }}
  >
    {children}
  </Typography>
);

const spotterUpdate = (hit: EarlySpotterHighlight) => {
  if (hit.new_classification) return `now ${hit.new_classification}`;
  if (hit.has_new_spectrum) return "new spectrum";
  return `${hit.viewers} viewers`;
};

export const HighlightsCard = ({ page }: { page: NewsFeedActivity }) => {
  const { highlight_budget, top_highlighted = [], early_spotter = [] } = page;
  return (
    <Paper>
      <Box
        sx={{ display: "flex", alignItems: "center", gap: 1, mb: 0.5 }}
        data-testid="highlightBudget"
      >
        <Typography variant="subtitle2">Highlights</Typography>
        {highlight_budget && (
          <Caption>
            {highlight_budget.remaining} of {highlight_budget.limit} left this
            week
          </Caption>
        )}
      </Box>
      {top_highlighted.map((source) => (
        <Row key={source.obj_id} objId={source.obj_id}>
          {source.classification && (
            <ClassificationPill>{source.classification}</ClassificationPill>
          )}
          <Caption>{source.count}</Caption>
        </Row>
      ))}
      {!top_highlighted.length && (
        <Typography variant="body2" color="textSecondary">
          None this week.
        </Typography>
      )}
      {early_spotter.length > 0 && (
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{ display: "block", mt: 1 }}
        >
          Updates on yours
        </Typography>
      )}
      {early_spotter.map((hit) => (
        <Row key={hit.obj_id} objId={hit.obj_id}>
          <Caption>{spotterUpdate(hit)}</Caption>
        </Row>
      ))}
    </Paper>
  );
};

export const PredictionsCard = ({ page }: { page: NewsFeedActivity }) => {
  const payoffs = page.prediction_payoffs;
  if (!payoffs || payoffs.total_resolved + payoffs.open === 0) return null;
  return (
    <Paper>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 0.5 }}>
        <Typography variant="subtitle2">Your predictions</Typography>
        <Caption>
          {[
            payoffs.total_resolved > 0 &&
              `${payoffs.wins} of ${payoffs.total_resolved} right`,
            payoffs.open > 0 && `${payoffs.open} open`,
          ]
            .filter(Boolean)
            .join(", ")}
        </Caption>
      </Box>
      {payoffs.resolved.map((result) => (
        <Row key={result.obj_id} objId={result.obj_id}>
          <Caption>
            {result.won
              ? `${result.actual_classification}, right`
              : `${result.prediction}, was ${result.actual_classification}`}
          </Caption>
        </Row>
      ))}
    </Paper>
  );
};

const UserChip = ({ id, onDelete }: { id: number; onDelete: () => void }) => {
  const { data } = useGetUserPublicProfileQuery(id);
  return (
    <Chip
      size="small"
      variant="outlined"
      label={userLabel(data)}
      onDelete={onDelete}
    />
  );
};

const SIGNAL_SECTIONS: [string, (keyof NewsFeedSignals)[]][] = [
  ["Following", ["followed_users", "watched_gcns"]],
  ["Shown less", ["muted_authors", "muted_classes"]],
  ["Hidden", ["hidden_objs", "muted_origins"]],
];

export const SignalChips = () => {
  const { values, toggle } = useFeedSignals();
  return (
    <>
      {SIGNAL_SECTIONS.filter(([, keys]) =>
        keys.some((key) => values(key).length > 0),
      ).map(([label, keys]) => (
        <Box key={label}>
          <Typography variant="caption" color="textSecondary">
            {label}
          </Typography>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
            {keys.flatMap((key) =>
              values(key).map((value) =>
                typeof value === "number" ? (
                  <UserChip
                    key={`${key}-${value}`}
                    id={value}
                    onDelete={() => toggle(key, value)}
                  />
                ) : (
                  <Chip
                    key={`${key}-${value}`}
                    size="small"
                    variant="outlined"
                    label={value}
                    onDelete={() => toggle(key, value)}
                  />
                ),
              ),
            )}
          </Box>
        </Box>
      ))}
    </>
  );
};
