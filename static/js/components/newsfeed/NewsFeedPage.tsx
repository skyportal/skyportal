import { useCallback, useEffect, useMemo, useState } from "react";
import { Link as RouterLink, useSearchParams } from "react-router-dom";

import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Popover from "@mui/material/Popover";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import FlareIcon from "@mui/icons-material/Flare";
import MusicNoteIcon from "@mui/icons-material/MusicNote";
import MusicOffIcon from "@mui/icons-material/MusicOff";
import PlayArrowIcon from "@mui/icons-material/PlayArrow";
import ShuffleIcon from "@mui/icons-material/Shuffle";
import TuneIcon from "@mui/icons-material/Tune";
import ViewAgendaOutlinedIcon from "@mui/icons-material/ViewAgendaOutlined";
import ViewCarouselIcon from "@mui/icons-material/ViewCarousel";
import VolumeOffOutlinedIcon from "@mui/icons-material/VolumeOffOutlined";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";

import Paper from "../Paper";
import SearchableSelect from "../SearchableSelect";
import SegmentedControl from "../SegmentedControl";
import {
  ACTIVITY_LABELS,
  ActivityFeed,
  groupKey,
} from "../user/ProfileActivity";
import { TeamBadge } from "../widget/WidgetCard";
import {
  useAddToFavoritesMutation,
  useGetFavoritesQuery,
  useRemoveFromFavoritesMutation,
} from "../../ducks/favorites";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  NewsFeedMode,
  NewsFeedSignals,
  TopHighlightedSource,
  useAddSourceReactionMutation,
  useGetNewsFeedActivityInfiniteQuery,
  useHighlightSourceMutation,
  usePlaceSourcePredictionMutation,
  useQuickCommentOnSourceMutation,
  useRemoveSourceReactionMutation,
  useUnhighlightSourceMutation,
  useWithdrawSourcePredictionMutation,
} from "../../ducks/newsFeed";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import { useActiveTeam } from "../../ducks/teams";
import {
  ActivityKind,
  SourceReactionKind,
  useGetUserPublicProfileQuery,
} from "../../ducks/users";
import { userLabel } from "../../utils/format";
import {
  ChocolateBetsRailCard,
  EarlySpotterCard,
  MorningBriefingPlayer,
  StoriesBar,
} from "./FeedExtras";
import {
  buildNarrationText,
  classificationAccent,
  getEnglishVoices,
} from "./RichFeedMedia";

const MODE_OPTIONS: readonly { value: NewsFeedMode; label: string }[] = [
  { value: "for_you", label: "For you" },
  { value: "latest", label: "Latest" },
];

const NEWSFEED_ACTIVITY_LABELS: [ActivityKind, string][] = [
  ...ACTIVITY_LABELS,
  ["gcn_events", "GCN events"],
  ["gcn_extractions", "GCN Circex notes"],
  ["tns_astronotes", "TNS AstroNotes"],
];

const ALL_KINDS: ActivityKind[] = NEWSFEED_ACTIVITY_LABELS.map(([key]) => key);
const GCN_KINDS: ActivityKind[] = ["gcn_events", "gcn_extractions"];

const QUICK_KIND_PILLS: readonly [ActivityKind, string][] = [
  ["tns_astronotes", "AstroNotes"],
  ["spectra", "Spectra"],
  ["classifications", "Classifications"],
  ["comments", "Comments"],
  ["sources_saved", "Saves"],
];

const AUTO_OPTIONS = [
  {
    key: "includeCommentsFromBots",
    label: "Comments from bots",
    tooltip: "Bot comments are those posted programmatically using API tokens",
  },
  {
    key: "includeAutomaticSaves",
    label: "Automatic saves",
    tooltip: "Sources saved by TNS, filter auto-save or bots",
  },
  {
    key: "includeAutomaticUploads",
    label: "Automatic uploads",
    tooltip: "Spectra uploaded by TNS or bots",
  },
] as const;

type AutoKey = (typeof AUTO_OPTIONS)[number]["key"];

const MUTED_ORIGINS_KEY = "skyportal.newsFeed.mutedOrigins";
const LAST_VISITED_KEY = "skyportal.newsFeed.lastVisitedAt";
const VOICE_NAME_KEY = "skyportal.newsFeed.voiceName";

const loadVoiceName = (): string => {
  try {
    return window.localStorage.getItem(VOICE_NAME_KEY) || "";
  } catch {
    return "";
  }
};

const loadMutedOrigins = (): string[] => {
  try {
    const raw = window.localStorage.getItem(MUTED_ORIGINS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed)
      ? parsed.filter((x): x is string => typeof x === "string")
      : [];
  } catch {
    return [];
  }
};

const checkLongAbsence = (): boolean => {
  try {
    const prev = Number(window.localStorage.getItem(LAST_VISITED_KEY) || "0");
    const now = Date.now();
    window.localStorage.setItem(LAST_VISITED_KEY, String(now));
    return prev > 0 && now - prev > 6 * 3600 * 1000;
  } catch {
    return false;
  }
};

interface TopHighlightedRailProps {
  items: TopHighlightedSource[];
  onFilterHighlighted: () => void;
  highlightedOnly: boolean;
}

const TopHighlightedRail = ({
  items,
  onFilterHighlighted,
  highlightedOnly,
}: TopHighlightedRailProps) => (
  <Paper sx={{ p: 1.5 }} data-testid="topHighlightedRail">
    <Box
      sx={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        mb: 1,
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
        <FlareIcon sx={{ fontSize: 18, color: "warning.main" }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          Top Highlighted this week
        </Typography>
      </Box>
      <Link
        component="button"
        variant="caption"
        underline="hover"
        onClick={onFilterHighlighted}
      >
        {highlightedOnly ? "Show all" : "See all"}
      </Link>
    </Box>
    {items.length === 0 ? (
      <Typography variant="caption" color="textSecondary">
        No highlighted sources yet this week. Spend one of your weekly
        highlights to boost a standout transient!
      </Typography>
    ) : (
      <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
        {items.map((item, idx) => {
          const accent = item.classification
            ? classificationAccent(item.classification)
            : null;
          return (
            <Box
              key={item.obj_id}
              component={RouterLink}
              to={`/source/${item.obj_id}`}
              sx={{
                display: "flex",
                alignItems: "center",
                gap: 1,
                textDecoration: "none",
                color: "inherit",
                p: 0.5,
                borderRadius: 1,
                "&:hover": { bgcolor: "action.hover" },
              }}
            >
              <Typography
                variant="caption"
                color="textSecondary"
                sx={{ width: 14, fontWeight: 700, textAlign: "center" }}
              >
                {idx + 1}
              </Typography>
              {item.thumbnail_url ? (
                <img
                  src={item.thumbnail_url}
                  alt={item.obj_id}
                  loading="lazy"
                  style={{
                    width: 38,
                    height: 38,
                    borderRadius: 6,
                    objectFit: "cover",
                    flexShrink: 0,
                  }}
                />
              ) : (
                <Box
                  sx={{
                    width: 38,
                    height: 38,
                    borderRadius: 1.5,
                    bgcolor: "action.selected",
                    flexShrink: 0,
                  }}
                />
              )}
              <Box sx={{ minWidth: 0, flexGrow: 1 }}>
                <Typography
                  variant="body2"
                  noWrap
                  sx={{ fontWeight: 600, fontSize: "0.82rem" }}
                >
                  {item.obj_id}
                </Typography>
                {item.classification && accent && (
                  <Typography
                    variant="caption"
                    noWrap
                    sx={{ color: accent.fg, fontWeight: 600, display: "block" }}
                  >
                    {item.classification}
                  </Typography>
                )}
              </Box>
              <Box
                sx={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 0.25,
                  color: "warning.main",
                  fontSize: "0.75rem",
                  fontWeight: 700,
                  flexShrink: 0,
                }}
              >
                <FlareIcon sx={{ fontSize: 14 }} />
                <span>{item.count}</span>
              </Box>
            </Box>
          );
        })}
      </Box>
    )}
  </Paper>
);

const MutedAuthorChip = ({
  authorId,
  onDelete,
}: {
  authorId: number;
  onDelete: () => void;
}) => {
  const { data: author } = useGetUserPublicProfileQuery(authorId);
  return <Chip size="small" label={userLabel(author)} onDelete={onDelete} />;
};

const NewsFeedPage = () => {
  const { activeTeam } = useActiveTeam();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode: NewsFeedMode =
    searchParams.get("mode") === "for_you" ? "for_you" : "latest";
  const [selectedKinds, setSelectedKinds] = useState<ActivityKind[]>(ALL_KINDS);
  const [autoOptions, setAutoOptions] = useState<Record<AutoKey, boolean>>({
    includeCommentsFromBots: false,
    includeAutomaticSaves: false,
    includeAutomaticUploads: false,
  });
  const [highlightedOnly, setHighlightedOnly] = useState(false);
  const [disagreementOnly, setDisagreementOnly] = useState(false);
  const [surpriseNonce, setSurpriseNonce] = useState(0);
  const [collapsed, setCollapsed] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [voiceName, setVoiceName] = useState<string>(loadVoiceName);
  const [availableVoices, setAvailableVoices] =
    useState<SpeechSynthesisVoice[]>(getEnglishVoices);
  const [sonifyEnabled, setSonifyEnabled] = useState(false);
  const [reelsMode, setReelsMode] = useState(false);
  const [briefingActive, setBriefingActive] = useState(false);
  const [briefingFocusKey, setBriefingFocusKey] = useState<string | null>(null);
  const [showWelcomeBack, setShowWelcomeBack] = useState(checkLongAbsence);
  const [groupIDs, setGroupIDs] = useState<number[]>([]);
  const [mutedOrigins, setMutedOrigins] = useState<string[]>(loadMutedOrigins);
  const [filterAnchor, setFilterAnchor] = useState<HTMLElement | null>(null);

  const { data: profile } = useGetProfileQuery();
  const [updatePreferences] = useUpdateUserPreferencesMutation();
  const [localSignals, setLocalSignals] = useState<NewsFeedSignals | null>(
    null,
  );
  const signals: NewsFeedSignals = useMemo(
    () =>
      localSignals ??
      ((profile?.preferences?.["newsFeedSignals"] as NewsFeedSignals) || {}),
    [localSignals, profile],
  );

  const patchSignals = useCallback(
    (updater: (prev: NewsFeedSignals) => NewsFeedSignals) => {
      const next = updater(signals);
      setLocalSignals(next);
      void updatePreferences({ newsFeedSignals: next });
    },
    [signals, updatePreferences],
  );

  const [highlightSource] = useHighlightSourceMutation();
  const [unhighlightSource] = useUnhighlightSourceMutation();
  const [addReaction] = useAddSourceReactionMutation();
  const [removeReaction] = useRemoveSourceReactionMutation();
  const [quickComment] = useQuickCommentOnSourceMutation();
  const [placePrediction] = usePlaceSourcePredictionMutation();
  const [withdrawPrediction] = useWithdrawSourcePredictionMutation();
  const { data: favoritesList } = useGetFavoritesQuery();
  const [addToFavorites] = useAddToFavoritesMutation();
  const [removeFromFavorites] = useRemoveFromFavoritesMutation();
  const favorites = useMemo(
    () => new Set(favoritesList ?? []),
    [favoritesList],
  );
  const followedAuthors = useMemo(
    () => new Set(signals.followed_users ?? []),
    [signals.followed_users],
  );
  const watchedObjs = useMemo(
    () => new Set(signals.watched_objs ?? []),
    [signals.watched_objs],
  );
  const watchedGcns = useMemo(
    () => new Set(signals.watched_gcns ?? []),
    [signals.watched_gcns],
  );

  // Populate voice list once the browser finishes loading system voices.
  useEffect(() => {
    if (
      typeof window === "undefined" ||
      typeof window.speechSynthesis === "undefined"
    ) {
      return undefined;
    }
    const refresh = () => setAvailableVoices(getEnglishVoices());
    window.speechSynthesis.addEventListener("voiceschanged", refresh);
    return () =>
      window.speechSynthesis.removeEventListener("voiceschanged", refresh);
  }, []);

  // `v` keyboard shortcut toggles auto-narration when not typing in an input.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "v") {
        setVoiceEnabled((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleModeChange = (next: NewsFeedMode) => {
    const params = new URLSearchParams(searchParams);
    if (next === "for_you") {
      params.set("mode", "for_you");
    } else {
      params.delete("mode");
    }
    setSearchParams(params, { replace: true });
  };

  const toggleKind = (key: ActivityKind) => {
    setSelectedKinds((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
    );
  };

  const handleQuickKind = (key: ActivityKind) => {
    const isSolo = selectedKinds.length === 1 && selectedKinds[0] === key;
    setSelectedKinds(isSolo ? ALL_KINDS : [key]);
  };

  const updateMutedOrigins = (next: string[]) => {
    setMutedOrigins(next);
    try {
      window.localStorage.setItem(MUTED_ORIGINS_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage errors in private browsing modes.
    }
  };

  const handleMuteOrigin = (origin: string) => {
    if (!mutedOrigins.includes(origin)) {
      updateMutedOrigins([...mutedOrigins, origin]);
    }
  };

  const handleUnmuteOrigin = (origin: string) => {
    updateMutedOrigins(mutedOrigins.filter((o) => o !== origin));
  };

  const handleToggleHighlight = (
    objId: string,
    currentlyHighlighted: boolean,
  ) => {
    if (currentlyHighlighted) {
      unhighlightSource(objId);
    } else {
      highlightSource(objId);
    }
  };

  const handleToggleReaction = (
    objId: string,
    reaction: SourceReactionKind,
    reacted: boolean,
  ) => {
    if (reacted) {
      removeReaction({ objId, reaction });
    } else {
      addReaction({ objId, reaction });
    }
  };

  const handleQuickComment = async (objId: string, text: string) => {
    await quickComment({ objId, text }).unwrap();
  };

  const handlePlacePrediction = (objId: string, prediction: string) => {
    placePrediction({ objId, prediction });
  };

  const handleWithdrawPrediction = (objId: string) => {
    withdrawPrediction(objId);
  };

  const handleToggleFavorite = (objId: string, isFavorite: boolean) => {
    if (isFavorite) {
      removeFromFavorites(objId);
    } else {
      addToFavorites(objId);
    }
  };

  const handleToggleFollowAuthor = (authorId: number) => {
    patchSignals((prev) => {
      const cur = prev.followed_users ?? [];
      const next = cur.includes(authorId)
        ? cur.filter((id) => id !== authorId)
        : [...cur, authorId];
      return { ...prev, followed_users: next };
    });
  };

  const handleToggleWatchObj = (objId: string) => {
    patchSignals((prev) => {
      const cur = prev.watched_objs ?? [];
      const next = cur.includes(objId)
        ? cur.filter((id) => id !== objId)
        : [...cur, objId];
      return { ...prev, watched_objs: next };
    });
  };

  const handleToggleWatchGcn = (dateobs: string) => {
    patchSignals((prev) => {
      const cur = prev.watched_gcns ?? [];
      const next = cur.includes(dateobs)
        ? cur.filter((d) => d !== dateobs)
        : [...cur, dateobs];
      return { ...prev, watched_gcns: next };
    });
  };

  const handleMuteClass = (clsName: string) => {
    patchSignals((prev) => {
      const cur = prev.muted_classes ?? [];
      if (cur.includes(clsName)) return prev;
      return { ...prev, muted_classes: [...cur, clsName] };
    });
  };

  const handleUnmuteClass = (clsName: string) => {
    patchSignals((prev) => ({
      ...prev,
      muted_classes: (prev.muted_classes ?? []).filter((c) => c !== clsName),
    }));
  };

  const handleMuteAuthor = (authorId: number) => {
    patchSignals((prev) => {
      const cur = prev.muted_authors ?? [];
      if (cur.includes(authorId)) return prev;
      return { ...prev, muted_authors: [...cur, authorId] };
    });
  };

  const handleUnmuteAuthor = (authorId: number) => {
    patchSignals((prev) => ({
      ...prev,
      muted_authors: (prev.muted_authors ?? []).filter((id) => id !== authorId),
    }));
  };

  const handleHideObj = (objId: string) => {
    patchSignals((prev) => {
      const cur = prev.hidden_objs ?? [];
      if (cur.includes(objId)) return prev;
      return { ...prev, hidden_objs: [...cur, objId] };
    });
  };

  const handleUnhideObj = (objId: string) => {
    patchSignals((prev) => ({
      ...prev,
      hidden_objs: (prev.hidden_objs ?? []).filter((id) => id !== objId),
    }));
  };

  const handleDwellClass = useCallback(
    (clsName: string) => {
      patchSignals((prev) => {
        const counts = { ...(prev.dwell_classes ?? {}) };
        counts[clsName] = (counts[clsName] ?? 0) + 1;
        return { ...prev, dwell_classes: counts };
      });
    },
    [patchSignals],
  );

  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const { data, isFetching, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetNewsFeedActivityInfiniteQuery({
      mode,
      kinds: selectedKinds,
      teamID: activeTeam?.id ?? null,
      groupIDs,
      includeCommentsFromBots: autoOptions.includeCommentsFromBots,
      includeAutomaticSaves: autoOptions.includeAutomaticSaves,
      includeAutomaticUploads: autoOptions.includeAutomaticUploads,
      highlightedOnly,
      disagreementOnly,
      mutedOrigins,
    });

  const pages = useMemo(() => {
    const hidden = new Set(signals.hidden_objs ?? []);
    return data?.pages.map((page) => ({
      ...page,
      items: page.items.filter(
        (item) => !item.obj_id || !hidden.has(item.obj_id),
      ),
    }));
  }, [data, signals.hidden_objs]);

  const firstPage = pages?.[0];
  const highlightBudget = firstPage?.highlight_budget;
  const topHighlighted = firstPage?.top_highlighted ?? [];
  const stories = firstPage?.stories ?? [];
  const earlySpotter = firstPage?.early_spotter ?? [];
  const predictionPayoffs = firstPage?.prediction_payoffs;

  const briefingSlides = useMemo(() => {
    const items = firstPage?.items ?? [];
    const objs = firstPage?.objs ?? {};
    return items.slice(0, 5).map((item, idx) => ({
      key: groupKey({ newest: item, items: [item] }, idx),
      label:
        item.obj_id || item.gcn?.aliases[0] || item.detail || "Activity update",
      narration: buildNarrationText(
        [item],
        item.obj_id ? objs[item.obj_id] : undefined,
      ),
    }));
  }, [firstPage]);

  const handleStopBriefing = useCallback(() => {
    setBriefingActive(false);
    setBriefingFocusKey(null);
  }, []);

  const activeFilterCount =
    (selectedKinds.length < ALL_KINDS.length ? 1 : 0) +
    Object.values(autoOptions).filter(Boolean).length +
    (highlightedOnly ? 1 : 0) +
    (disagreementOnly ? 1 : 0) +
    (groupIDs.length > 0 ? 1 : 0) +
    (mutedOrigins.length > 0 ? 1 : 0) +
    ((signals.muted_classes?.length ?? 0) > 0 ? 1 : 0) +
    ((signals.muted_authors?.length ?? 0) > 0 ? 1 : 0) +
    ((signals.hidden_objs?.length ?? 0) > 0 ? 1 : 0);

  return (
    <Box sx={{ maxWidth: 1080, mx: "auto" }}>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: {
            xs: "minmax(0, 1fr)",
            lg: reelsMode
              ? "minmax(0, 740px)"
              : "minmax(0, 700px) minmax(240px, 280px)",
          },
          justifyContent: "center",
          alignItems: "start",
          gap: 3,
        }}
      >
        <Box sx={{ minWidth: 0 }}>
          {!reelsMode && (
            <StoriesBar
              stories={stories}
              onFilterGroup={(gid) => setGroupIDs([gid])}
            />
          )}

          {showWelcomeBack && briefingSlides.length > 0 && !briefingActive && (
            <Paper
              sx={{
                mb: 1.5,
                px: 1.5,
                py: 1,
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 1,
                borderColor: "primary.main",
                bgcolor: "rgba(59, 130, 246, 0.06)",
              }}
            >
              <Typography variant="body2">
                Welcome back — catch up on the top {briefingSlides.length} items
                in 60 seconds.
              </Typography>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <Link
                  component="button"
                  variant="body2"
                  sx={{ fontWeight: 700 }}
                  onClick={() => {
                    setShowWelcomeBack(false);
                    setBriefingActive(true);
                  }}
                >
                  Play briefing
                </Link>
                <Link
                  component="button"
                  variant="caption"
                  color="textSecondary"
                  onClick={() => setShowWelcomeBack(false)}
                >
                  Dismiss
                </Link>
              </Box>
            </Paper>
          )}

          <Paper
            sx={{
              position: "sticky",
              top: 64,
              zIndex: 10,
              px: 1.5,
              py: 1,
              mb: 1.5,
              backdropFilter: "blur(10px)",
            }}
          >
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: 1,
              }}
            >
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <Typography variant="h6" sx={{ fontWeight: 700 }}>
                  News feed
                </Typography>
                <TeamBadge />
              </Box>
              <SegmentedControl
                value={mode}
                options={MODE_OPTIONS}
                onChange={handleModeChange}
              />
              <Box sx={{ display: "flex", alignItems: "center", gap: 0.25 }}>
                {briefingSlides.length > 0 && (
                  <Tooltip title="Play 60-second audio briefing of top items">
                    <IconButton
                      size="small"
                      data-testid="playBriefingButton"
                      aria-label="Play briefing"
                      color={briefingActive ? "primary" : "default"}
                      onClick={() => {
                        setBriefingActive((prev) => {
                          if (prev) setBriefingFocusKey(null);
                          return !prev;
                        });
                      }}
                    >
                      <PlayArrowIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                )}
                <Tooltip
                  title={
                    voiceEnabled
                      ? "Voice briefing on — pauses read the source aloud (v)"
                      : "Enable voice briefing when you pause on a source (v)"
                  }
                >
                  <IconButton
                    size="small"
                    data-testid="voiceToggleButton"
                    aria-label={
                      voiceEnabled
                        ? "Disable voice briefing"
                        : "Enable voice briefing"
                    }
                    color={voiceEnabled ? "primary" : "default"}
                    onClick={() => setVoiceEnabled((prev) => !prev)}
                  >
                    {voiceEnabled ? (
                      <VolumeUpIcon fontSize="small" />
                    ) : (
                      <VolumeOffOutlinedIcon fontSize="small" />
                    )}
                  </IconButton>
                </Tooltip>
                <Tooltip
                  title={
                    sonifyEnabled
                      ? "Light-curve chime on"
                      : "Enable subtle light-curve sonification chime on focus"
                  }
                >
                  <IconButton
                    size="small"
                    data-testid="sonifyToggleButton"
                    aria-label={
                      sonifyEnabled
                        ? "Disable light-curve chime"
                        : "Enable light-curve chime"
                    }
                    color={sonifyEnabled ? "primary" : "default"}
                    onClick={() => setSonifyEnabled((prev) => !prev)}
                  >
                    {sonifyEnabled ? (
                      <MusicNoteIcon fontSize="small" />
                    ) : (
                      <MusicOffIcon fontSize="small" />
                    )}
                  </IconButton>
                </Tooltip>
                <Tooltip
                  title={
                    reelsMode
                      ? "Switch to stream view"
                      : "Focus view (snap-scroll one source at a time)"
                  }
                >
                  <IconButton
                    size="small"
                    data-testid="reelsToggleButton"
                    aria-label={
                      reelsMode
                        ? "Switch to stream view"
                        : "Switch to focus view"
                    }
                    color={reelsMode ? "primary" : "default"}
                    onClick={() => setReelsMode((prev) => !prev)}
                  >
                    {reelsMode ? (
                      <ViewAgendaOutlinedIcon fontSize="small" />
                    ) : (
                      <ViewCarouselIcon fontSize="small" />
                    )}
                  </IconButton>
                </Tooltip>
                <Tooltip title="Activity, bot, and group filters">
                  <IconButton
                    size="small"
                    data-testid="newsFeedFiltersButton"
                    aria-label="Open feed filters"
                    color={activeFilterCount > 0 ? "primary" : "default"}
                    onClick={(event) => setFilterAnchor(event.currentTarget)}
                  >
                    <Badge
                      badgeContent={activeFilterCount}
                      color="primary"
                      invisible={activeFilterCount === 0}
                    >
                      <TuneIcon fontSize="small" />
                    </Badge>
                  </IconButton>
                </Tooltip>
              </Box>
            </Box>
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 0.75,
                mt: 1,
              }}
            >
              <Chip
                size="small"
                label="All"
                variant={
                  selectedKinds.length === ALL_KINDS.length &&
                  !highlightedOnly &&
                  !disagreementOnly
                    ? "filled"
                    : "outlined"
                }
                color={
                  selectedKinds.length === ALL_KINDS.length &&
                  !highlightedOnly &&
                  !disagreementOnly
                    ? "primary"
                    : "default"
                }
                onClick={() => {
                  setSelectedKinds(ALL_KINDS);
                  setHighlightedOnly(false);
                  setDisagreementOnly(false);
                }}
              />
              <Chip
                size="small"
                icon={<FlareIcon sx={{ fontSize: 15 }} />}
                label="Highlighted"
                data-testid="highlightedQuickChip"
                variant={highlightedOnly ? "filled" : "outlined"}
                color={highlightedOnly ? "warning" : "default"}
                onClick={() => setHighlightedOnly((prev) => !prev)}
              />
              <Tooltip title="Sources where ML classifiers disagree on incompatible classes (needs a human eye)">
                <Chip
                  size="small"
                  icon={<CompareArrowsIcon sx={{ fontSize: 15 }} />}
                  label="ML clash"
                  data-testid="disagreementQuickChip"
                  variant={disagreementOnly ? "filled" : "outlined"}
                  color={disagreementOnly ? "warning" : "default"}
                  onClick={() => setDisagreementOnly((prev) => !prev)}
                />
              </Tooltip>
              <Chip
                size="small"
                label="GCN"
                data-testid="gcnQuickChip"
                variant={
                  selectedKinds.length === GCN_KINDS.length &&
                  GCN_KINDS.every((k) => selectedKinds.includes(k))
                    ? "filled"
                    : "outlined"
                }
                color={
                  selectedKinds.length === GCN_KINDS.length &&
                  GCN_KINDS.every((k) => selectedKinds.includes(k))
                    ? "secondary"
                    : "default"
                }
                onClick={() => {
                  const isGcnOnly =
                    selectedKinds.length === GCN_KINDS.length &&
                    GCN_KINDS.every((k) => selectedKinds.includes(k));
                  setSelectedKinds(isGcnOnly ? ALL_KINDS : GCN_KINDS);
                }}
              />
              {QUICK_KIND_PILLS.map(([key, label]) => {
                const active =
                  selectedKinds.length === 1 && selectedKinds[0] === key;
                return (
                  <Chip
                    key={key}
                    size="small"
                    label={label}
                    variant={active ? "filled" : "outlined"}
                    color={active ? "primary" : "default"}
                    onClick={() => handleQuickKind(key)}
                  />
                );
              })}
              <Box sx={{ flexGrow: 1 }} />
              <Tooltip title="Jump to a random interesting source (prioritizes ML clashes & highlights)">
                <Chip
                  size="small"
                  variant="outlined"
                  icon={<ShuffleIcon sx={{ fontSize: 15 }} />}
                  label="Surprise me"
                  data-testid="surpriseMeButton"
                  disabled={!firstPage?.items?.length}
                  onClick={() => setSurpriseNonce((prev) => prev + 1)}
                />
              </Tooltip>
              {highlightBudget && (
                <Typography
                  variant="caption"
                  color="textSecondary"
                  data-testid="highlightBudgetLabel"
                >
                  {highlightBudget.remaining} of {highlightBudget.limit} weekly
                  highlights left
                </Typography>
              )}
              <Link
                component="button"
                variant="caption"
                color="textSecondary"
                underline="hover"
                onClick={() => setCollapsed((prev) => !prev)}
              >
                {collapsed ? "Expand" : "Compact"}
              </Link>
            </Box>
          </Paper>

          <MorningBriefingPlayer
            slides={briefingSlides}
            active={briefingActive}
            voiceName={voiceName || null}
            onStop={handleStopBriefing}
            onFocusSlide={setBriefingFocusKey}
          />

          <Popover
            open={Boolean(filterAnchor)}
            anchorEl={filterAnchor}
            onClose={() => setFilterAnchor(null)}
            anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
            transformOrigin={{ vertical: "top", horizontal: "right" }}
            slotProps={{
              paper: { sx: { width: 320, p: 2, maxHeight: "80vh" } },
            }}
          >
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                mb: 0.5,
              }}
            >
              <Typography variant="subtitle2">Show activity</Typography>
              <Link
                component="button"
                variant="caption"
                color="textSecondary"
                underline="hover"
                onClick={() =>
                  setSelectedKinds(
                    selectedKinds.length === ALL_KINDS.length ? [] : ALL_KINDS,
                  )
                }
              >
                {selectedKinds.length === ALL_KINDS.length ? "None" : "All"}
              </Link>
            </Box>
            <Box sx={{ display: "flex", flexDirection: "column" }}>
              {NEWSFEED_ACTIVITY_LABELS.map(([key, label]) => (
                <FormControlLabel
                  key={key}
                  sx={{ ml: -0.75, my: -0.25 }}
                  control={
                    <Checkbox
                      size="small"
                      checked={selectedKinds.includes(key)}
                      onChange={() => toggleKind(key)}
                      data-testid={`activityKind_${key}`}
                    />
                  }
                  label={<Typography variant="body2">{label}</Typography>}
                />
              ))}
            </Box>
            <Divider sx={{ my: 1.25 }} />
            <Box sx={{ display: "flex", flexDirection: "column" }}>
              {AUTO_OPTIONS.map(({ key, label, tooltip }) => (
                <Tooltip key={key} placement="left" title={tooltip}>
                  <FormControlLabel
                    sx={{ ml: -0.75, my: -0.25 }}
                    control={
                      <Checkbox
                        size="small"
                        checked={autoOptions[key]}
                        onChange={(event) =>
                          setAutoOptions((prev) => ({
                            ...prev,
                            [key]: event.target.checked,
                          }))
                        }
                        data-testid={`activityAuto_${key}`}
                      />
                    }
                    label={
                      <Typography variant="body2" color="textSecondary">
                        {label}
                      </Typography>
                    }
                  />
                </Tooltip>
              ))}
            </Box>
            <Divider sx={{ my: 1.25 }} />
            <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
              <FormControlLabel
                sx={{ ml: -0.75, my: -0.25 }}
                control={
                  <Checkbox
                    size="small"
                    checked={highlightedOnly}
                    onChange={(event) =>
                      setHighlightedOnly(event.target.checked)
                    }
                    data-testid="highlightedOnlyCheckbox"
                  />
                }
                label={
                  <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
                    <FlareIcon sx={{ fontSize: 16, color: "warning.main" }} />
                    <Typography variant="body2">Highlighted only</Typography>
                  </Box>
                }
              />
              <FormControlLabel
                sx={{ ml: -0.75, my: -0.25 }}
                control={
                  <Checkbox
                    size="small"
                    checked={disagreementOnly}
                    onChange={(event) =>
                      setDisagreementOnly(event.target.checked)
                    }
                    data-testid="disagreementOnlyCheckbox"
                  />
                }
                label={
                  <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
                    <CompareArrowsIcon
                      sx={{ fontSize: 16, color: "warning.main" }}
                    />
                    <Typography variant="body2">
                      ML model disagreement only
                    </Typography>
                  </Box>
                }
              />
              <SearchableSelect
                multiple
                id="newsFeedActivityGroups"
                label="Filter by group"
                options={groups}
                getOptionLabel={(group: any) => group.name}
                isOptionEqualToValue={(a: any, b: any) => a.id === b.id}
                value={groups.filter((group: any) =>
                  groupIDs.includes(group.id),
                )}
                onChange={(_e: any, selected: any[]) =>
                  setGroupIDs(selected.map((group: any) => group.id))
                }
                filterSelectedOptions
              />
              {availableVoices.length > 0 && (
                <TextField
                  select
                  size="small"
                  label="Briefing voice"
                  value={voiceName}
                  onChange={(event) => {
                    const next = event.target.value;
                    setVoiceName(next);
                    try {
                      window.localStorage.setItem(VOICE_NAME_KEY, next);
                    } catch {
                      // Ignore storage errors in private browsing modes.
                    }
                  }}
                >
                  <MenuItem value="">Auto (best available)</MenuItem>
                  {availableVoices.slice(0, 20).map((v) => (
                    <MenuItem key={v.name} value={v.name}>
                      {v.name}
                    </MenuItem>
                  ))}
                </TextField>
              )}
              {mutedOrigins.length > 0 && (
                <Box>
                  <Typography
                    variant="caption"
                    color="textSecondary"
                    sx={{ display: "block", mb: 0.5 }}
                  >
                    Hidden annotation origins
                  </Typography>
                  <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
                    {mutedOrigins.map((origin) => (
                      <Chip
                        key={origin}
                        size="small"
                        label={origin}
                        onDelete={() => handleUnmuteOrigin(origin)}
                        data-testid={`mutedOrigin_${origin}`}
                      />
                    ))}
                  </Box>
                </Box>
              )}
              {(signals.muted_classes?.length ?? 0) > 0 && (
                <Box>
                  <Typography
                    variant="caption"
                    color="textSecondary"
                    sx={{ display: "block", mb: 0.5 }}
                  >
                    Demoted classes
                  </Typography>
                  <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
                    {signals.muted_classes!.map((cls) => (
                      <Chip
                        key={cls}
                        size="small"
                        label={cls}
                        onDelete={() => handleUnmuteClass(cls)}
                      />
                    ))}
                  </Box>
                </Box>
              )}
              {(signals.muted_authors?.length ?? 0) > 0 && (
                <Box>
                  <Typography
                    variant="caption"
                    color="textSecondary"
                    sx={{ display: "block", mb: 0.5 }}
                  >
                    Demoted authors
                  </Typography>
                  <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
                    {signals.muted_authors!.map((authorId) => (
                      <MutedAuthorChip
                        key={authorId}
                        authorId={authorId}
                        onDelete={() => handleUnmuteAuthor(authorId)}
                      />
                    ))}
                  </Box>
                </Box>
              )}
              {(signals.hidden_objs?.length ?? 0) > 0 && (
                <Box>
                  <Typography
                    variant="caption"
                    color="textSecondary"
                    sx={{ display: "block", mb: 0.5 }}
                  >
                    Hidden sources
                  </Typography>
                  <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>
                    {signals.hidden_objs!.map((oid) => (
                      <Chip
                        key={oid}
                        size="small"
                        label={oid}
                        onDelete={() => handleUnhideObj(oid)}
                      />
                    ))}
                  </Box>
                </Box>
              )}
            </Box>
          </Popover>

          <ActivityFeed
            pages={pages}
            linkAuthor
            richMode
            voiceEnabled={voiceEnabled && !briefingActive}
            voiceName={voiceName || null}
            sonifyEnabled={sonifyEnabled}
            reelsMode={reelsMode}
            showMediaWithComments
            collapseBurstRuns={mode === "latest" && !reelsMode}
            ranked={mode === "for_you"}
            collapsed={collapsed}
            isFetching={isFetching}
            hasNextPage={Boolean(hasNextPage)}
            isFetchingNextPage={isFetchingNextPage}
            onFetchNextPage={fetchNextPage}
            autoLoad
            focusCardKey={briefingFocusKey}
            surpriseNonce={surpriseNonce}
            favorites={favorites}
            followedAuthors={followedAuthors}
            watchedObjs={watchedObjs}
            watchedGcns={watchedGcns}
            onToggleFavorite={handleToggleFavorite}
            onToggleHighlight={handleToggleHighlight}
            onToggleReaction={handleToggleReaction}
            onPlacePrediction={handlePlacePrediction}
            onWithdrawPrediction={handleWithdrawPrediction}
            onQuickComment={handleQuickComment}
            onToggleFollowAuthor={handleToggleFollowAuthor}
            onToggleWatchObj={handleToggleWatchObj}
            onToggleWatchGcn={handleToggleWatchGcn}
            onMuteClass={handleMuteClass}
            onMuteAuthor={handleMuteAuthor}
            onHideObj={handleHideObj}
            onDwellClass={handleDwellClass}
            highlightRemaining={highlightBudget?.remaining}
            highlightLimit={highlightBudget?.limit}
            onMuteOrigin={handleMuteOrigin}
            emptyMessage="No recent activity matches these filters."
          />
        </Box>

        {!reelsMode && (
          <Box
            sx={{
              display: { xs: "none", lg: "flex" },
              flexDirection: "column",
              gap: 1.5,
              position: "sticky",
              top: 80,
            }}
          >
            <EarlySpotterCard highlights={earlySpotter} />
            <ChocolateBetsRailCard payoffs={predictionPayoffs} />
            <TopHighlightedRail
              items={topHighlighted}
              highlightedOnly={highlightedOnly}
              onFilterHighlighted={() => setHighlightedOnly((prev) => !prev)}
            />
            <Paper sx={{ px: 1.5, py: 1 }}>
              <Typography
                variant="caption"
                color="textSecondary"
                sx={{ display: "block", lineHeight: 1.6 }}
              >
                Shortcuts: <strong>j / k</strong> next/prev · <strong>h</strong>{" "}
                highlight · <strong>f</strong> favorite · <strong>v</strong>{" "}
                voice · double-tap cutout to highlight
              </Typography>
            </Paper>
          </Box>
        )}
      </Box>
    </Box>
  );
};

export default NewsFeedPage;
