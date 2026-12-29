import { MouseEvent, useState } from "react";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import MoreHorizIcon from "@mui/icons-material/MoreHoriz";

import Button from "../Button";
import CommentForm from "../comment/CommentForm";
import FavoritesButton from "../listing/FavoritesButton";
import SimilarObjects from "../source/SimilarObjects";
import useFeedSignals from "./useFeedSignals";
import { userLabel } from "../../utils/format";
import { useGetProfileQuery } from "../../ducks/profile";
import { useAddCommentMutation } from "../../ducks/source";
import {
  useAddSourceReactionMutation,
  useHighlightSourceMutation,
  usePlaceSourcePredictionMutation,
  useRemoveSourceReactionMutation,
  useUnhighlightSourceMutation,
  useWithdrawSourcePredictionMutation,
} from "../../ducks/newsFeed";
import type {
  ActivityItem,
  ActivityObj,
  ActivityPrediction,
  PredictionPresetKey,
  SourceReactionKind,
} from "../../ducks/users";

const REACTIONS: [SourceReactionKind, string][] = [
  ["telescope", "Needs spectrum"],
  ["eyes", "Watching"],
  ["rocket", "Follow-up"],
  ["bogus", "Likely bogus"],
];

const PREDICTIONS: Record<PredictionPresetKey, string[]> = {
  extragalactic: ["SN Ia", "SN II", "SN Ib/c", "SLSN"],
  nuclear: ["TDE", "AGN", "Nuclear SN"],
  fast: ["CV", "Afterglow", "Kilonova", "FBOT"],
  variable: ["CV", "Flare star", "Periodic", "Nova"],
};

const actionSx = {
  textTransform: "none",
  fontWeight: 500,
  color: "text.secondary",
  minWidth: 0,
  px: 1,
};

const predictionText = (prediction: ActivityPrediction) => {
  const { my_prediction, actual_classification, my_won, counts, total } =
    prediction;
  if (!my_prediction) return null;
  if (actual_classification) {
    const result = my_won === null ? "" : my_won ? " (right)" : " (wrong)";
    return `You predicted ${my_prediction}, classified ${actual_classification}${result}`;
  }
  if (!counts || total < 2) return null;
  const shares = Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([name, count]) => `${Math.round((100 * count) / total)}% ${name}`);
  return `${total} predictions: ${shares.join(", ")}`;
};

interface PostActionsProps {
  item: ActivityItem;
  obj: ActivityObj | undefined;
}

const PostActions = ({ item, obj }: PostActionsProps) => {
  const [menu, setMenu] = useState<{ name: string; anchor: Element } | null>(
    null,
  );
  const [commenting, setCommenting] = useState(false);
  const [showSimilar, setShowSimilar] = useState(false);
  const { data: profile } = useGetProfileQuery();
  const { values, toggle } = useFeedSignals();
  const [addComment] = useAddCommentMutation();
  const [highlight] = useHighlightSourceMutation();
  const [unhighlight] = useUnhighlightSourceMutation();
  const [addReaction] = useAddSourceReactionMutation();
  const [removeReaction] = useRemoveSourceReactionMutation();
  const [predict] = usePlaceSourcePredictionMutation();
  const [withdrawPrediction] = useWithdrawSourcePredictionMutation();

  if (item.gcn) {
    const { dateobs } = item.gcn;
    return (
      <Box sx={{ mt: 1, ml: -1 }}>
        <Button
          size="small"
          sx={actionSx}
          onClick={() => toggle("watched_gcns", dateobs)}
        >
          {values("watched_gcns").includes(dateobs)
            ? "Unfollow event"
            : "Follow event"}
        </Button>
      </Box>
    );
  }

  // AstroNote cards can reference multiple objects (or none); don't attach
  // single-source actions (Highlight, React, Comment, Predict class, Favorite)
  // that would silently act on only the first matched source.
  if (item.astronote) return null;

  const objId = item.obj_id;
  if (!objId || !obj) return null;

  const { author } = item;
  const { classification, prediction, reactions } = obj;
  const highlighted = Boolean(obj.highlight?.highlighted_by_me);
  const highlightCount = obj.highlight?.count ?? 0;
  const result = prediction && predictionText(prediction);
  const origin = item.kind === "annotations" ? item.detail : null;

  const openMenu = (name: string) => (event: MouseEvent) =>
    setMenu({ name, anchor: event.currentTarget });
  const menuProps = (name: string) => ({
    anchorEl: menu?.anchor ?? null,
    open: menu?.name === name,
    onClose: () => setMenu(null),
    transitionDuration: 50,
  });
  const choose = (action: () => void) => () => {
    setMenu(null);
    action();
  };
  const toggleReaction = (reaction: SourceReactionKind) =>
    (reactions?.[reaction]?.reacted_by_me ? removeReaction : addReaction)({
      objId,
      reaction,
    });

  return (
    <>
      {result && (
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{ display: "block", mt: 1 }}
        >
          {result}
        </Typography>
      )}
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 0.5,
          mt: 1,
          ml: -1,
        }}
      >
        <Tooltip
          title={(obj.highlight?.users ?? [])
            .map((user) => userLabel(user))
            .join(", ")}
        >
          <Button
            size="small"
            data-testid={`highlightButton_${objId}`}
            sx={{ ...actionSx, ...(highlighted && { color: "primary.main" }) }}
            onClick={() => (highlighted ? unhighlight : highlight)(objId)}
          >
            {highlighted ? "Highlighted" : "Highlight"}
            {highlightCount > 0 && ` (${highlightCount})`}
          </Button>
        </Tooltip>
        <Button size="small" sx={actionSx} onClick={openMenu("react")}>
          React
        </Button>
        <Button
          size="small"
          sx={actionSx}
          onClick={() => setCommenting(!commenting)}
        >
          Comment
        </Button>
        {prediction && !prediction.closed && (
          <Button
            size="small"
            sx={{
              ...actionSx,
              ...(prediction.my_prediction && { color: "primary.main" }),
            }}
            onClick={openMenu("predict")}
          >
            {prediction.my_prediction
              ? `Predicted ${prediction.my_prediction}`
              : "Predict class"}
          </Button>
        )}
        {REACTIONS.map(([reaction, label]) => {
          const entry = reactions?.[reaction];
          return entry?.count ? (
            <Chip
              key={reaction}
              size="small"
              variant="outlined"
              color={entry.reacted_by_me ? "primary" : "default"}
              label={`${label} (${entry.count})`}
              data-testid={`reaction_${reaction}_${objId}`}
              onClick={() => toggleReaction(reaction)}
            />
          ) : null;
        })}
        <Box
          sx={{ display: "flex", alignItems: "center", gap: 0.5, ml: "auto" }}
        >
          <FavoritesButton sourceID={objId} />
          <IconButton
            size="small"
            aria-label="More actions"
            onClick={openMenu("more")}
          >
            <MoreHorizIcon fontSize="small" />
          </IconButton>
        </Box>
      </Box>
      {commenting && (
        <Box sx={{ mt: 1 }}>
          <CommentForm
            addComment={(data) => addComment({ obj_id: objId, ...data })}
            onClose={() => setCommenting(false)}
          />
        </Box>
      )}
      {showSimilar && (
        <Box sx={{ mt: 1 }}>
          <SimilarObjects objId={objId} />
        </Box>
      )}
      <Menu {...menuProps("react")}>
        {REACTIONS.map(([reaction, label]) => (
          <MenuItem
            key={reaction}
            dense
            selected={Boolean(reactions?.[reaction]?.reacted_by_me)}
            onClick={choose(() => toggleReaction(reaction))}
          >
            {label}
          </MenuItem>
        ))}
      </Menu>
      {prediction && (
        <Menu {...menuProps("predict")}>
          {[
            ...new Set([
              ...PREDICTIONS[prediction.default_preset],
              ...Object.values(PREDICTIONS).flat(),
              "Other",
            ]),
          ].map((name) => (
            <MenuItem
              key={name}
              dense
              selected={name === prediction.my_prediction}
              onClick={choose(() => predict({ objId, prediction: name }))}
            >
              {name}
            </MenuItem>
          ))}
          {prediction.my_prediction && (
            <MenuItem
              dense
              sx={{ borderTop: 1, borderColor: "divider" }}
              onClick={choose(() => withdrawPrediction(objId))}
            >
              Withdraw
            </MenuItem>
          )}
        </Menu>
      )}
      <Menu {...menuProps("more")}>
        <MenuItem dense onClick={choose(() => setShowSimilar(!showSimilar))}>
          {showSimilar ? "Hide similar sources" : "Similar sources"}
        </MenuItem>
        {author && author.id !== profile?.id && (
          <MenuItem
            dense
            onClick={choose(() => toggle("followed_users", author.id))}
          >
            {values("followed_users").includes(author.id)
              ? "Unfollow"
              : "Follow"}{" "}
            {userLabel(author)}
          </MenuItem>
        )}
        {author && author.id !== profile?.id && (
          <MenuItem
            dense
            onClick={choose(() => toggle("muted_authors", author.id))}
          >
            {values("muted_authors").includes(author.id)
              ? "Unmute"
              : "Show less from"}{" "}
            {userLabel(author)}
          </MenuItem>
        )}
        {classification && (
          <MenuItem
            dense
            onClick={choose(() => toggle("muted_classes", classification.name))}
          >
            {values("muted_classes").includes(classification.name)
              ? "Unmute"
              : "Show less"}{" "}
            {classification.name}
          </MenuItem>
        )}
        {origin && (
          <MenuItem
            dense
            onClick={choose(() => toggle("muted_origins", origin))}
          >
            Hide {origin} annotations
          </MenuItem>
        )}
        <MenuItem dense onClick={choose(() => toggle("hidden_objs", objId))}>
          Hide this source
        </MenuItem>
      </Menu>
    </>
  );
};

export default PostActions;
