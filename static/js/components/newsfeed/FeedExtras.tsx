import { useEffect, useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import ArticleIcon from "@mui/icons-material/Article";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import ChevronLeftIcon from "@mui/icons-material/ChevronLeft";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import CloseIcon from "@mui/icons-material/Close";
import EmojiEventsIcon from "@mui/icons-material/EmojiEvents";
import GroupsIcon from "@mui/icons-material/Groups";
import NightsStayIcon from "@mui/icons-material/NightsStay";
import PauseIcon from "@mui/icons-material/Pause";
import PlayArrowIcon from "@mui/icons-material/PlayArrow";
import PublicIcon from "@mui/icons-material/Public";
import SkipNextIcon from "@mui/icons-material/SkipNext";
import SkipPreviousIcon from "@mui/icons-material/SkipPrevious";
import StopIcon from "@mui/icons-material/Stop";

import Paper from "../Paper";
import type {
  EarlySpotterHighlight,
  StoryItem,
  UserPredictionPayoffs,
} from "../../ducks/newsFeed";
import type {
  ActivityPrediction,
  PredictionPresetKey,
} from "../../ducks/users";
import { useGetSimilarSourcesQuery } from "../../ducks/similarity";
import {
  AstroNoteCardBody,
  GcnCardBody,
  PhotometryStats,
  classificationAccent,
  speakBriefing,
} from "./RichFeedMedia";

const SEEN_STORIES_KEY = "skyportal.newsFeed.seenStories";

const loadSeenStories = (): string[] => {
  try {
    const raw = window.localStorage.getItem(SEEN_STORIES_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed)
      ? parsed.filter((x): x is string => typeof x === "string")
      : [];
  } catch {
    return [];
  }
};

const STORY_RING_GRADIENTS: Record<StoryItem["kind"], string> = {
  gcn: "linear-gradient(135deg, #8b5cf6, #ec4899)",
  astronote: "linear-gradient(135deg, #10b981, #06b6d4)",
  observing_run: "linear-gradient(135deg, #f59e0b, #ef4444)",
  group: "linear-gradient(135deg, #06b6d4, #3b82f6)",
};

const storyIcon = (kind: StoryItem["kind"]) => {
  if (kind === "gcn")
    return <PublicIcon sx={{ fontSize: 22, color: "#8b5cf6" }} />;
  if (kind === "astronote")
    return <ArticleIcon sx={{ fontSize: 22, color: "#10b981" }} />;
  if (kind === "observing_run")
    return <NightsStayIcon sx={{ fontSize: 22, color: "#f59e0b" }} />;
  return <GroupsIcon sx={{ fontSize: 22, color: "#0ea5e9" }} />;
};

interface StoriesBarProps {
  stories: StoryItem[];
  onFilterGroup?: (groupId: number) => void;
}

export const StoriesBar = ({ stories, onFilterGroup }: StoriesBarProps) => {
  const [seenIds, setSeenIds] = useState<string[]>(loadSeenStories);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);

  const markSeen = (id: string) => {
    setSeenIds((prev) => {
      if (prev.includes(id)) return prev;
      const next = [...prev, id].slice(-60);
      try {
        window.localStorage.setItem(SEEN_STORIES_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors in private mode.
      }
      return next;
    });
  };

  const openStory = (idx: number) => {
    const story = stories[idx];
    if (!story) return;
    setActiveIndex(idx);
    markSeen(story.id);
  };

  const stepStory = (delta: number) => {
    setActiveIndex((prev) => {
      if (prev === null) return null;
      const next = prev + delta;
      if (next < 0 || next >= stories.length) return null;
      const target = stories[next];
      if (target) markSeen(target.id);
      return next;
    });
  };

  if (!stories.length) return null;

  const activeStory =
    activeIndex !== null ? (stories[activeIndex] ?? null) : null;

  return (
    <>
      <Box
        data-testid="storiesBar"
        sx={{
          display: "flex",
          gap: 1.5,
          overflowX: "auto",
          pb: 1,
          mb: 1.5,
          px: 0.5,
          scrollbarWidth: "thin",
        }}
      >
        {stories.map((story, idx) => {
          const seen = seenIds.includes(story.id);
          return (
            <ButtonBase
              key={story.id}
              data-testid={`storyRing_${story.kind}`}
              onClick={() => openStory(idx)}
              sx={{
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: 0.5,
                width: 78,
                flexShrink: 0,
                borderRadius: 2,
                p: 0.5,
                "&:hover": { bgcolor: "action.hover" },
              }}
            >
              <Box
                sx={{
                  p: "2.5px",
                  borderRadius: "50%",
                  background: seen
                    ? "rgba(148, 163, 184, 0.35)"
                    : STORY_RING_GRADIENTS[story.kind],
                }}
              >
                <Box
                  sx={{
                    width: 48,
                    height: 48,
                    borderRadius: "50%",
                    bgcolor: "background.paper",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                  }}
                >
                  {storyIcon(story.kind)}
                </Box>
              </Box>
              <Typography
                variant="caption"
                noWrap
                sx={{
                  width: "100%",
                  textAlign: "center",
                  fontWeight: seen ? 400 : 600,
                  fontSize: "0.7rem",
                  color: seen ? "text.secondary" : "text.primary",
                }}
              >
                {story.title}
              </Typography>
              <Typography
                variant="caption"
                noWrap
                color="textSecondary"
                sx={{ width: "100%", textAlign: "center", fontSize: "0.62rem" }}
              >
                {story.subtitle}
              </Typography>
            </ButtonBase>
          );
        })}
      </Box>

      <Dialog
        open={Boolean(activeStory)}
        onClose={() => setActiveIndex(null)}
        maxWidth="sm"
        fullWidth
        data-testid="storyViewerDialog"
      >
        {activeStory && activeIndex !== null && (
          <Box sx={{ p: 2.5 }}>
            <Box sx={{ display: "flex", gap: 0.5, mb: 2 }}>
              {stories.map((s, idx) => (
                <Box
                  key={s.id}
                  sx={{
                    flex: 1,
                    height: 3,
                    borderRadius: 999,
                    bgcolor:
                      idx <= activeIndex
                        ? "primary.main"
                        : "action.disabledBackground",
                  }}
                />
              ))}
            </Box>

            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                mb: 1.5,
              }}
            >
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                {storyIcon(activeStory.kind)}
                <Box>
                  <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                    {activeStory.title}
                  </Typography>
                  <Typography variant="caption" color="textSecondary">
                    {activeStory.subtitle}
                  </Typography>
                </Box>
              </Box>
              <IconButton
                size="small"
                aria-label="Close story"
                onClick={() => setActiveIndex(null)}
              >
                <CloseIcon fontSize="small" />
              </IconButton>
            </Box>

            {activeStory.kind === "gcn" && activeStory.gcn && (
              <GcnCardBody kind="gcn_events" gcn={activeStory.gcn} />
            )}

            {activeStory.kind === "astronote" && activeStory.astronote && (
              <AstroNoteCardBody astronote={activeStory.astronote} />
            )}

            {activeStory.kind === "observing_run" && activeStory.run && (
              <Box
                sx={{
                  p: 1.5,
                  borderRadius: 1.5,
                  bgcolor: "rgba(245, 158, 11, 0.08)",
                  border: 1,
                  borderColor: "rgba(245, 158, 11, 0.3)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 1,
                }}
              >
                <Typography variant="body2">
                  <strong>{activeStory.run.instrument}</strong> ·{" "}
                  {activeStory.run.calendar_date} · {activeStory.run.n_targets}{" "}
                  queued target
                  {activeStory.run.n_targets === 1 ? "" : "s"}
                </Typography>
                {(activeStory.run.pi || activeStory.run.observers) && (
                  <Typography variant="caption" color="textSecondary">
                    {activeStory.run.pi ? `PI: ${activeStory.run.pi}` : ""}
                    {activeStory.run.pi && activeStory.run.observers
                      ? " · "
                      : ""}
                    {activeStory.run.observers
                      ? `Observers: ${activeStory.run.observers}`
                      : ""}
                  </Typography>
                )}
                {activeStory.run.sample_targets.length > 0 && (
                  <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
                    {activeStory.run.sample_targets.map((oid) => (
                      <Chip
                        key={oid}
                        size="small"
                        component={RouterLink}
                        to={`/source/${oid}`}
                        clickable
                        label={oid}
                        onClick={() => setActiveIndex(null)}
                      />
                    ))}
                  </Box>
                )}
              </Box>
            )}

            {activeStory.kind === "group" && activeStory.group && (
              <Box
                sx={{
                  p: 1.5,
                  borderRadius: 1.5,
                  bgcolor: "rgba(14, 165, 233, 0.08)",
                  border: 1,
                  borderColor: "rgba(14, 165, 233, 0.3)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 1,
                }}
              >
                <Typography variant="body2">
                  <strong>{activeStory.group.recent_count}</strong> new sources
                  saved in <strong>{activeStory.group.name}</strong> over the
                  past 48h.
                </Typography>
                {activeStory.group.sample_objs.length > 0 && (
                  <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
                    {activeStory.group.sample_objs.map((oid) => (
                      <Chip
                        key={oid}
                        size="small"
                        component={RouterLink}
                        to={`/source/${oid}`}
                        clickable
                        label={oid}
                        onClick={() => setActiveIndex(null)}
                      />
                    ))}
                  </Box>
                )}
              </Box>
            )}

            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                mt: 2,
              }}
            >
              <Box sx={{ display: "flex", gap: 0.5 }}>
                <IconButton
                  size="small"
                  disabled={activeIndex === 0}
                  onClick={() => stepStory(-1)}
                  aria-label="Previous story"
                >
                  <ChevronLeftIcon />
                </IconButton>
                <IconButton
                  size="small"
                  disabled={activeIndex >= stories.length - 1}
                  onClick={() => stepStory(1)}
                  aria-label="Next story"
                >
                  <ChevronRightIcon />
                </IconButton>
              </Box>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
                {activeStory.kind === "group" &&
                  activeStory.group &&
                  onFilterGroup && (
                    <Link
                      component="button"
                      variant="body2"
                      onClick={() => {
                        onFilterGroup(activeStory.group!.id);
                        setActiveIndex(null);
                      }}
                    >
                      Filter feed to group
                    </Link>
                  )}
                {activeStory.link.startsWith("http") ? (
                  <Link
                    href={activeStory.link}
                    target="_blank"
                    rel="noreferrer"
                    variant="body2"
                    sx={{ fontWeight: 700 }}
                    onClick={() => setActiveIndex(null)}
                  >
                    Open on TNS →
                  </Link>
                ) : (
                  <Link
                    component={RouterLink}
                    to={activeStory.link}
                    variant="body2"
                    sx={{ fontWeight: 700 }}
                    onClick={() => setActiveIndex(null)}
                  >
                    Open details →
                  </Link>
                )}
              </Box>
            </Box>
          </Box>
        )}
      </Dialog>
    </>
  );
};

interface BriefingSlide {
  key: string;
  label: string;
  narration: string;
}

interface MorningBriefingPlayerProps {
  slides: BriefingSlide[];
  active: boolean;
  voiceName?: string | null | undefined;
  onStop: () => void;
  onFocusSlide: (cardKey: string) => void;
}

export const MorningBriefingPlayer = ({
  slides,
  active,
  voiceName,
  onStop,
  onFocusSlide,
}: MorningBriefingPlayerProps) => {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);

  const safeIndex = Math.min(index, Math.max(slides.length - 1, 0));
  const current = slides[safeIndex];

  useEffect(() => {
    if (!active || paused || !current) return undefined;
    onFocusSlide(current.key);

    const advance = () => {
      setIndex((prev) => {
        if (prev + 1 >= slides.length) {
          onStop();
          return 0;
        }
        return prev + 1;
      });
    };

    if (
      typeof window !== "undefined" &&
      typeof window.speechSynthesis !== "undefined" &&
      current.narration
    ) {
      speakBriefing(current.narration, {
        voiceName,
        onEnd: advance,
      });
      return () => {
        window.speechSynthesis.cancel();
      };
    }

    const timer = window.setTimeout(advance, 4500);
    return () => window.clearTimeout(timer);
  }, [active, paused, current, slides.length, voiceName, onFocusSlide, onStop]);

  if (!active || !current) return null;

  return (
    <Paper
      data-testid="morningBriefingPlayer"
      sx={{
        mb: 1.5,
        px: 1.5,
        py: 1,
        borderColor: "primary.main",
        bgcolor: "rgba(59, 130, 246, 0.08)",
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 1,
        }}
      >
        <Box sx={{ minWidth: 0, flexGrow: 1 }}>
          <Typography
            variant="caption"
            color="primary"
            sx={{ fontWeight: 700 }}
          >
            BRIEFING · {safeIndex + 1} / {slides.length}
          </Typography>
          <Typography variant="body2" noWrap sx={{ fontWeight: 600 }}>
            {current.label}
          </Typography>
        </Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.25 }}>
          <IconButton
            size="small"
            disabled={safeIndex === 0}
            aria-label="Previous briefing item"
            onClick={() => setIndex((prev) => Math.max(prev - 1, 0))}
          >
            <SkipPreviousIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            aria-label={paused ? "Resume briefing" : "Pause briefing"}
            onClick={() => {
              if (!paused && typeof window.speechSynthesis !== "undefined") {
                window.speechSynthesis.cancel();
              }
              setPaused((prev) => !prev);
            }}
          >
            {paused ? (
              <PlayArrowIcon fontSize="small" />
            ) : (
              <PauseIcon fontSize="small" />
            )}
          </IconButton>
          <IconButton
            size="small"
            disabled={safeIndex >= slides.length - 1}
            aria-label="Next briefing item"
            onClick={() =>
              setIndex((prev) => Math.min(prev + 1, slides.length - 1))
            }
          >
            <SkipNextIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            aria-label="Stop briefing"
            onClick={() => {
              if (typeof window.speechSynthesis !== "undefined") {
                window.speechSynthesis.cancel();
              }
              setIndex(0);
              setPaused(false);
              onStop();
            }}
          >
            <StopIcon fontSize="small" />
          </IconButton>
        </Box>
      </Box>
      <LinearProgress
        variant="determinate"
        value={((safeIndex + 1) / slides.length) * 100}
        sx={{ mt: 0.75, height: 3, borderRadius: 999 }}
      />
    </Paper>
  );
};

interface SimilarSourcesStripProps {
  objId: string;
  onClose: () => void;
}

export const SimilarSourcesStrip = ({
  objId,
  onClose,
}: SimilarSourcesStripProps) => {
  const { data, isFetching, isError } = useGetSimilarSourcesQuery({
    objId,
    topK: 4,
  });
  const neighbors = data?.neighbors ?? [];

  return (
    <Box
      data-testid={`similarStrip_${objId}`}
      sx={{
        mt: 1.25,
        p: 1,
        borderRadius: 1.5,
        bgcolor: "action.hover",
        border: 1,
        borderColor: "divider",
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          mb: 0.75,
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
          <AutoAwesomeIcon sx={{ fontSize: 15, color: "primary.main" }} />
          <Typography variant="caption" sx={{ fontWeight: 700 }}>
            More like {objId}
          </Typography>
        </Box>
        <IconButton size="small" onClick={onClose} aria-label="Close similar">
          <CloseIcon sx={{ fontSize: 15 }} />
        </IconButton>
      </Box>
      {isFetching ? (
        <Typography variant="caption" color="textSecondary">
          Finding similar sources...
        </Typography>
      ) : isError || !neighbors.length ? (
        <Typography variant="caption" color="textSecondary">
          No similar sources available right now.
        </Typography>
      ) : (
        <Box
          sx={{
            display: "flex",
            gap: 1,
            overflowX: "auto",
            pb: 0.25,
          }}
        >
          {neighbors.map((n: any) => {
            const cls = n.classification as string | null | undefined;
            const accent = cls ? classificationAccent(cls) : null;
            return (
              <Box
                key={n.obj_id}
                component={RouterLink}
                to={`/source/${n.obj_id}`}
                sx={{
                  minWidth: 148,
                  p: 1,
                  borderRadius: 1.25,
                  bgcolor: "background.paper",
                  border: 1,
                  borderColor: "divider",
                  textDecoration: "none",
                  color: "inherit",
                  flexShrink: 0,
                  "&:hover": { borderColor: "primary.main" },
                }}
              >
                <Typography
                  variant="caption"
                  noWrap
                  sx={{ fontWeight: 700, display: "block" }}
                >
                  {n.obj_id}
                </Typography>
                <Box
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    gap: 0.5,
                    mt: 0.4,
                    flexWrap: "wrap",
                  }}
                >
                  {cls && accent && (
                    <Typography
                      variant="caption"
                      sx={{
                        fontSize: "0.66rem",
                        fontWeight: 700,
                        color: accent.fg,
                      }}
                    >
                      {cls}
                    </Typography>
                  )}
                  {n.redshift != null && (
                    <Typography
                      variant="caption"
                      color="textSecondary"
                      sx={{ fontSize: "0.66rem" }}
                    >
                      z={Number(n.redshift).toFixed(3)}
                    </Typography>
                  )}
                </Box>
                {n.score != null && (
                  <Typography
                    variant="caption"
                    color="textSecondary"
                    sx={{ fontSize: "0.64rem", display: "block", mt: 0.25 }}
                  >
                    {Math.round(Number(n.score) * 100)}% match
                  </Typography>
                )}
              </Box>
            );
          })}
        </Box>
      )}
    </Box>
  );
};

export const EarlySpotterCard = ({
  highlights,
}: {
  highlights: EarlySpotterHighlight[];
}) => {
  if (!highlights.length) return null;
  return (
    <Paper
      sx={{
        p: 1.5,
        borderColor: "rgba(245, 158, 11, 0.4)",
        bgcolor: "rgba(245, 158, 11, 0.05)",
      }}
      data-testid="earlySpotterCard"
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, mb: 0.75 }}>
        <EmojiEventsIcon sx={{ fontSize: 18, color: "warning.main" }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          Early Spotter
        </Typography>
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75 }}>
        {highlights.map((h) => {
          const actionText =
            h.via === "telescope"
              ? "You requested 🔭 on"
              : h.via === "rocket"
                ? "You flagged 🚀"
                : h.first_highlighter
                  ? "First to highlight"
                  : "You highlighted";
          const outcomes: string[] = [];
          if (h.new_classification) {
            outcomes.push(`classified ${h.new_classification}`);
          }
          if (h.has_new_spectrum) {
            outcomes.push("got a new spectrum");
          }
          if (h.viewers >= 5) {
            outcomes.push(`${h.viewers} views`);
          }
          return (
            <Typography key={h.obj_id} variant="caption" color="textSecondary">
              {actionText}{" "}
              <Link
                component={RouterLink}
                to={`/source/${h.obj_id}`}
                sx={{ fontWeight: 700 }}
              >
                {h.obj_id}
              </Link>{" "}
              — {outcomes.join(" · ")}!
            </Typography>
          );
        })}
      </Box>
    </Paper>
  );
};

export const PREDICTION_PRESETS: Record<
  PredictionPresetKey,
  { label: string; options: readonly string[] }
> = {
  extragalactic: {
    label: "Extragalactic",
    options: ["SN Ia", "SN II", "SN Ib/c", "SLSN", "Other"],
  },
  nuclear: {
    label: "Nuclear",
    options: ["TDE", "AGN", "Nuclear SN", "Other"],
  },
  fast: {
    label: "Fast",
    options: ["CV", "Afterglow", "Kilonova", "FBOT", "Other"],
  },
  variable: {
    label: "Variable",
    options: ["CV", "Flare star", "Periodic", "Nova", "Other"],
  },
};

const PRESET_ORDER: readonly PredictionPresetKey[] = [
  "extragalactic",
  "nuclear",
  "fast",
  "variable",
];

interface ChocolateBetBarProps {
  objId: string;
  prediction: ActivityPrediction;
  onPredict: (objId: string, choice: string) => void;
  onWithdraw?: ((objId: string) => void) | undefined;
  compact?: boolean;
}

export const ChocolateBetBar = ({
  objId,
  prediction,
  onPredict,
  onWithdraw,
  compact = false,
}: ChocolateBetBarProps) => {
  const [presetKey, setPresetKey] = useState<PredictionPresetKey>(
    prediction.default_preset || "extragalactic",
  );
  const [editing, setEditing] = useState(false);
  const [expanded, setExpanded] = useState(!compact);

  // Already classified and nobody bet on it — stay completely out of the way.
  if (prediction.closed && prediction.total === 0) return null;

  const sortedCounts = prediction.counts
    ? Object.entries(prediction.counts).sort((a, b) => b[1] - a[1])
    : [];

  const crowdText =
    sortedCounts.length > 0 && prediction.total > 0
      ? sortedCounts
          .slice(0, 3)
          .map(
            ([label, cnt]) =>
              `${Math.round((cnt / prediction.total) * 100)}% ${label}`,
          )
          .join(" · ")
      : null;

  // Resolved verdict view (human classification has landed).
  if (prediction.closed) {
    return (
      <Box
        data-testid={`chocolateBetResult_${objId}`}
        sx={{
          mt: compact ? 0.5 : 0.75,
          px: compact ? 0.75 : 1,
          py: compact ? 0.35 : 0.5,
          borderRadius: 1.5,
          border: 1,
          borderColor:
            prediction.my_won === true
              ? "rgba(16, 185, 129, 0.45)"
              : prediction.my_won === false
                ? "rgba(245, 158, 11, 0.4)"
                : "divider",
          bgcolor:
            prediction.my_won === true
              ? "rgba(16, 185, 129, 0.08)"
              : prediction.my_won === false
                ? "rgba(245, 158, 11, 0.07)"
                : "action.hover",
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 0.75,
        }}
      >
        <Typography
          variant="caption"
          sx={{
            fontWeight: 700,
            color:
              prediction.my_won === true
                ? "#059669"
                : prediction.my_won === false
                  ? "#d97706"
                  : "text.secondary",
          }}
        >
          {prediction.my_won === true
            ? `🍫 Called it! You bet ${prediction.my_prediction} → ${prediction.actual_classification}`
            : prediction.my_won === false
              ? `🍫 You called ${prediction.my_prediction} → classified ${prediction.actual_classification}`
              : `🍫 Crowd bets (${prediction.total}):`}
        </Typography>
        {crowdText && (
          <Typography variant="caption" color="textSecondary">
            {crowdText} ({prediction.total}{" "}
            {prediction.total === 1 ? "bet" : "bets"})
          </Typography>
        )}
      </Box>
    );
  }

  // Open & caller already placed a bet (and not actively changing it): reveal crowd split!
  if (prediction.my_prediction && !editing) {
    return (
      <Box
        data-testid={`chocolateBetLocked_${objId}`}
        sx={{
          mt: compact ? 0.5 : 0.75,
          px: compact ? 0.75 : 1,
          py: compact ? 0.35 : 0.5,
          borderRadius: 1.5,
          border: 1,
          borderColor: "rgba(180, 83, 9, 0.35)",
          bgcolor: "rgba(180, 83, 9, 0.06)",
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 0.75,
        }}
      >
        <Chip
          size="small"
          label={`🍫 Your call: ${prediction.my_prediction}`}
          onDelete={onWithdraw ? () => onWithdraw(objId) : undefined}
          sx={{
            height: 22,
            fontSize: "0.7rem",
            fontWeight: 700,
            color: "#b45309",
            bgcolor: "rgba(245, 158, 11, 0.16)",
            border: 1,
            borderColor: "rgba(245, 158, 11, 0.45)",
          }}
        />
        {crowdText && (
          <Typography
            variant="caption"
            color="textSecondary"
            data-testid={`chocolateBetCrowd_${objId}`}
          >
            Crowd: {crowdText} ({prediction.total}{" "}
            {prediction.total === 1 ? "bet" : "bets"})
          </Typography>
        )}
        <Link
          component="button"
          type="button"
          variant="caption"
          color="textSecondary"
          underline="hover"
          onClick={() => setEditing(true)}
          sx={{ ml: "auto" }}
        >
          Change
        </Link>
      </Box>
    );
  }

  // Compact collapsed trigger on the front-page widget until clicked.
  if (compact && !expanded) {
    return (
      <Box sx={{ mt: 0.4, display: "flex", alignItems: "center", gap: 0.75 }}>
        <ButtonBase
          data-testid={`widgetChocolateBetToggle_${objId}`}
          onClick={() => setExpanded(true)}
          sx={{
            px: 0.75,
            py: 0.15,
            borderRadius: 999,
            border: 1,
            borderColor: "rgba(180, 83, 9, 0.35)",
            color: "#b45309",
            fontSize: "0.66rem",
            fontWeight: 600,
            "&:hover": { bgcolor: "rgba(245, 158, 11, 0.1)" },
          }}
        >
          🍫 Make a call
          {prediction.total > 0 ? ` (${prediction.total})` : ""}
        </ButtonBase>
      </Box>
    );
  }

  const preset =
    PREDICTION_PRESETS[presetKey] ?? PREDICTION_PRESETS.extragalactic;
  const cyclePreset = () => {
    const idx = PRESET_ORDER.indexOf(presetKey);
    const next = PRESET_ORDER[(idx + 1) % PRESET_ORDER.length]!;
    setPresetKey(next);
  };

  return (
    <Box
      data-testid={`chocolateBetOpen_${objId}`}
      sx={{
        mt: compact ? 0.5 : 0.75,
        px: compact ? 0.75 : 1,
        py: compact ? 0.4 : 0.6,
        borderRadius: 1.5,
        border: 1,
        borderColor: "divider",
        bgcolor: "action.hover",
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 0.5,
      }}
    >
      <Typography
        variant="caption"
        sx={{ fontWeight: 700, color: "text.secondary", mr: 0.25 }}
      >
        🍫 Call it:
      </Typography>
      {preset.options.map((choice) => {
        const selected = prediction.my_prediction === choice;
        return (
          <ButtonBase
            key={choice}
            data-testid={`chocolateBetChoice_${objId}_${choice}`}
            onClick={() => {
              onPredict(objId, choice);
              setEditing(false);
            }}
            sx={{
              px: 0.8,
              py: 0.2,
              borderRadius: 999,
              border: 1,
              borderColor: selected ? "#b45309" : "divider",
              bgcolor: selected
                ? "rgba(245, 158, 11, 0.18)"
                : "background.paper",
              color: selected ? "#b45309" : "text.primary",
              fontSize: "0.7rem",
              fontWeight: 600,
              "&:hover": {
                borderColor: "#b45309",
                color: "#b45309",
              },
            }}
          >
            {choice}
          </ButtonBase>
        );
      })}
      <Box
        sx={{
          ml: "auto",
          display: "inline-flex",
          alignItems: "center",
          gap: 0.75,
        }}
      >
        {prediction.total > 0 && !prediction.my_prediction && (
          <Typography variant="caption" color="textSecondary">
            {prediction.total} {prediction.total === 1 ? "bet" : "bets"} hidden
          </Typography>
        )}
        <Link
          component="button"
          type="button"
          variant="caption"
          color="textSecondary"
          underline="hover"
          data-testid={`chocolateBetPreset_${objId}`}
          onClick={cyclePreset}
          title="Switch option set (Extragalactic / Nuclear / Fast / Variable)"
        >
          {preset.label} ↻
        </Link>
        {editing && (
          <Link
            component="button"
            type="button"
            variant="caption"
            color="textSecondary"
            underline="hover"
            onClick={() => setEditing(false)}
          >
            Cancel
          </Link>
        )}
      </Box>
    </Box>
  );
};

export const ChocolateBetsRailCard = ({
  payoffs,
}: {
  payoffs?: UserPredictionPayoffs | undefined;
}) => {
  if (!payoffs || (payoffs.total_resolved === 0 && payoffs.open === 0)) {
    return null;
  }
  const hitPct =
    payoffs.total_resolved > 0
      ? Math.round((payoffs.wins / payoffs.total_resolved) * 100)
      : null;

  return (
    <Paper
      sx={{
        p: 1.5,
        borderColor: "rgba(180, 83, 9, 0.35)",
        bgcolor: "rgba(180, 83, 9, 0.04)",
      }}
      data-testid="chocolateBetsRailCard"
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          mb: 0.75,
        }}
      >
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          🍫 Chocolate Bets
        </Typography>
        <Typography
          variant="caption"
          color="textSecondary"
          sx={{ fontWeight: 600 }}
        >
          {payoffs.total_resolved > 0
            ? `${payoffs.wins}/${payoffs.total_resolved} (${hitPct}%)`
            : `${payoffs.open} open`}
        </Typography>
      </Box>
      {payoffs.resolved.length > 0 ? (
        <Box sx={{ display: "flex", flexDirection: "column", gap: 0.6 }}>
          {payoffs.resolved.map((item) => (
            <Typography
              key={item.obj_id}
              variant="caption"
              color="textSecondary"
            >
              <Box
                component="span"
                sx={{
                  fontWeight: 700,
                  color: item.won ? "#059669" : "#d97706",
                  mr: 0.5,
                }}
              >
                {item.won ? "✓" : "×"}
              </Box>
              <Link
                component={RouterLink}
                to={`/source/${item.obj_id}`}
                sx={{ fontWeight: 700 }}
              >
                {item.obj_id}
              </Link>{" "}
              — called {item.prediction} → {item.actual_classification}
            </Typography>
          ))}
        </Box>
      ) : (
        <Typography variant="caption" color="textSecondary">
          {payoffs.open} open {payoffs.open === 1 ? "bet" : "bets"} awaiting
          spectroscopic / human classification.
        </Typography>
      )}
    </Paper>
  );
};

let sharedAudioCtx: AudioContext | null = null;

/** Subtle Web Audio sonification chime mapped to light-curve trend or GCN alert. */
export const playLightCurveChime = (
  stats: PhotometryStats | null,
  isGcn: boolean,
) => {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext })
        .webkitAudioContext;
    if (!AudioCtx) return;
    if (!sharedAudioCtx) {
      sharedAudioCtx = new AudioCtx();
    }
    if (sharedAudioCtx.state === "suspended") {
      void sharedAudioCtx.resume();
    }
    const ctx = sharedAudioCtx;
    const now = ctx.currentTime;
    const notes = isGcn
      ? [659.25, 880] // E5 -> A5 cosmic ping
      : stats?.deltaMag != null && stats.deltaMag > 0
        ? [523.25, 659.25, 783.99] // C5 -> E5 -> G5 brightening
        : stats?.deltaMag != null && stats.deltaMag < 0
          ? [440, 349.23] // A4 -> F4 fading
          : [440, 523.25]; // gentle neutral ping

    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + idx * 0.08);
      gain.gain.setValueAtTime(0.0001, now + idx * 0.08);
      gain.gain.exponentialRampToValueAtTime(0.04, now + idx * 0.08 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.08 + 0.24);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + idx * 0.08);
      osc.stop(now + idx * 0.08 + 0.26);
    });
  } catch {
    // Ignore audio context errors when browser blocks autoplay.
  }
};
