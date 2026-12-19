import { useEffect, useMemo, useState } from "react";
import { Link as RouterLink, useSearchParams } from "react-router-dom";

import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import Popover from "@mui/material/Popover";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import LocalFireDepartmentIcon from "@mui/icons-material/LocalFireDepartment";
import TuneIcon from "@mui/icons-material/Tune";
import ViewAgendaOutlinedIcon from "@mui/icons-material/ViewAgendaOutlined";
import ViewCarouselIcon from "@mui/icons-material/ViewCarousel";
import VolumeOffOutlinedIcon from "@mui/icons-material/VolumeOffOutlined";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";

import Paper from "../Paper";
import SearchableSelect from "../SearchableSelect";
import SegmentedControl from "../SegmentedControl";
import { ACTIVITY_LABELS, ActivityFeed } from "../user/ProfileActivity";
import { TeamBadge } from "../widget/WidgetCard";
import {
  useAddToFavoritesMutation,
  useGetFavoritesQuery,
  useRemoveFromFavoritesMutation,
} from "../../ducks/favorites";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  NewsFeedMode,
  TopHypedSource,
  useGetNewsFeedActivityInfiniteQuery,
  useHypeSourceMutation,
  useUnhypeSourceMutation,
} from "../../ducks/newsFeed";
import { useActiveTeam } from "../../ducks/teams";
import type { ActivityKind } from "../../ducks/users";
import { classificationAccent } from "./RichFeedMedia";

const MODE_OPTIONS: readonly { value: NewsFeedMode; label: string }[] = [
  { value: "for_you", label: "For you" },
  { value: "latest", label: "Latest" },
];

const NEWSFEED_ACTIVITY_LABELS: [ActivityKind, string][] = [
  ...ACTIVITY_LABELS,
  ["gcn_events", "GCN events"],
  ["gcn_extractions", "GCN Circex notes"],
];

const ALL_KINDS: ActivityKind[] = NEWSFEED_ACTIVITY_LABELS.map(([key]) => key);

const GCN_KINDS: ActivityKind[] = ["gcn_events", "gcn_extractions"];

const QUICK_KIND_PILLS: readonly [ActivityKind, string][] = [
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

interface TopHypedRailProps {
  items: TopHypedSource[];
  onFilterHyped: () => void;
  hypedOnly: boolean;
}

const TopHypedRail = ({
  items,
  onFilterHyped,
  hypedOnly,
}: TopHypedRailProps) => (
  <Paper sx={{ p: 1.5 }} data-testid="topHypedRail">
    <Box
      sx={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        mb: 1,
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
        <LocalFireDepartmentIcon sx={{ fontSize: 18, color: "warning.main" }} />
        <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
          Top Hyped this week
        </Typography>
      </Box>
      <Link
        component="button"
        variant="caption"
        underline="hover"
        onClick={onFilterHyped}
      >
        {hypedOnly ? "Show all" : "See all"}
      </Link>
    </Box>
    {items.length === 0 ? (
      <Typography variant="caption" color="textSecondary">
        No hyped sources yet this week. Spend one of your weekly hypes to boost
        a standout transient!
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
                <LocalFireDepartmentIcon sx={{ fontSize: 14 }} />
                <span>{item.count}</span>
              </Box>
            </Box>
          );
        })}
      </Box>
    )}
  </Paper>
);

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
  const [hypedOnly, setHypedOnly] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [reelsMode, setReelsMode] = useState(false);
  const [groupIDs, setGroupIDs] = useState<number[]>([]);
  const [mutedOrigins, setMutedOrigins] = useState<string[]>(loadMutedOrigins);
  const [filterAnchor, setFilterAnchor] = useState<HTMLElement | null>(null);

  const [hypeSource] = useHypeSourceMutation();
  const [unhypeSource] = useUnhypeSourceMutation();
  const { data: favoritesList } = useGetFavoritesQuery();
  const [addToFavorites] = useAddToFavoritesMutation();
  const [removeFromFavorites] = useRemoveFromFavoritesMutation();
  const favorites = useMemo(
    () => new Set(favoritesList ?? []),
    [favoritesList],
  );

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

  const handleToggleHype = (objId: string, currentlyHyped: boolean) => {
    if (currentlyHyped) {
      unhypeSource(objId);
    } else {
      hypeSource(objId);
    }
  };

  const handleToggleFavorite = (objId: string, isFavorite: boolean) => {
    if (isFavorite) {
      removeFromFavorites(objId);
    } else {
      addToFavorites(objId);
    }
  };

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
      hypedOnly,
      mutedOrigins,
    });

  const hypeBudget = data?.pages[0]?.hype_budget;
  const topHyped = data?.pages[0]?.top_hyped ?? [];

  const activeFilterCount =
    (selectedKinds.length < ALL_KINDS.length ? 1 : 0) +
    Object.values(autoOptions).filter(Boolean).length +
    (hypedOnly ? 1 : 0) +
    (groupIDs.length > 0 ? 1 : 0) +
    (mutedOrigins.length > 0 ? 1 : 0);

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
                  selectedKinds.length === ALL_KINDS.length && !hypedOnly
                    ? "filled"
                    : "outlined"
                }
                color={
                  selectedKinds.length === ALL_KINDS.length && !hypedOnly
                    ? "primary"
                    : "default"
                }
                onClick={() => {
                  setSelectedKinds(ALL_KINDS);
                  setHypedOnly(false);
                }}
              />
              <Chip
                size="small"
                icon={<LocalFireDepartmentIcon sx={{ fontSize: 15 }} />}
                label="Hyped"
                data-testid="hypedQuickChip"
                variant={hypedOnly ? "filled" : "outlined"}
                color={hypedOnly ? "warning" : "default"}
                onClick={() => setHypedOnly((prev) => !prev)}
              />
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
              {hypeBudget && (
                <Typography
                  variant="caption"
                  color="textSecondary"
                  data-testid="hypeBudgetLabel"
                >
                  {hypeBudget.remaining} of {hypeBudget.limit} weekly hypes left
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

          <Popover
            open={Boolean(filterAnchor)}
            anchorEl={filterAnchor}
            onClose={() => setFilterAnchor(null)}
            anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
            transformOrigin={{ vertical: "top", horizontal: "right" }}
            slotProps={{
              paper: { sx: { width: 310, p: 2, maxHeight: "80vh" } },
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
                    checked={hypedOnly}
                    onChange={(event) => setHypedOnly(event.target.checked)}
                    data-testid="hypedOnlyCheckbox"
                  />
                }
                label={
                  <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
                    <LocalFireDepartmentIcon
                      sx={{ fontSize: 16, color: "warning.main" }}
                    />
                    <Typography variant="body2">Hyped only</Typography>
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
            </Box>
          </Popover>

          <ActivityFeed
            pages={data?.pages}
            linkAuthor
            richMode
            voiceEnabled={voiceEnabled}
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
            favorites={favorites}
            onToggleFavorite={handleToggleFavorite}
            onToggleHype={handleToggleHype}
            hypeRemaining={hypeBudget?.remaining}
            hypeLimit={hypeBudget?.limit}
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
            <TopHypedRail
              items={topHyped}
              hypedOnly={hypedOnly}
              onFilterHyped={() => setHypedOnly((prev) => !prev)}
            />
            <Paper sx={{ px: 1.5, py: 1 }}>
              <Typography
                variant="caption"
                color="textSecondary"
                sx={{ display: "block", lineHeight: 1.6 }}
              >
                Shortcuts: <strong>j / k</strong> next/prev · <strong>h</strong>{" "}
                hype · <strong>f</strong> favorite · <strong>v</strong> voice
              </Typography>
            </Paper>
          </Box>
        )}
      </Box>
    </Box>
  );
};

export default NewsFeedPage;
