import { useCallback, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Checkbox from "@mui/material/Checkbox";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";

import Button from "../Button";
import Paper from "../Paper";
import SearchableSelect from "../SearchableSelect";
import SegmentedControl from "../SegmentedControl";
import { ACTIVITY_LABELS, ActivityFeed } from "../user/ProfileActivity";
import { TeamBadge } from "../widget/WidgetCard";
import { HighlightsCard, PredictionsCard, SignalChips } from "./FeedSidebar";
import PostActions from "./PostActions";
import { briefingLabel, buildItemNarration, isSpeechSupported } from "./speech";
import useFeedImpressions, { feedImpressionKey } from "./useFeedImpressions";
import useFeedSignals from "./useFeedSignals";
import VoiceBriefing, { BriefingSlide } from "./VoiceBriefing";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  NewsFeedMode,
  useGetNewsFeedActivityInfiniteQuery,
} from "../../ducks/newsFeed";
import { useActiveTeam } from "../../ducks/teams";
import type { ActivityKind } from "../../ducks/users";

const MODE_OPTIONS: readonly { value: NewsFeedMode; label: string }[] = [
  { value: "for_you", label: "For you" },
  { value: "latest", label: "Latest" },
];

const KIND_LABELS: [ActivityKind, string][] = [
  ...ACTIVITY_LABELS,
  ["gcn_events", "GCN events"],
  ["gcn_extractions", "GCN circulars"],
  ["tns_astronotes", "TNS AstroNotes"],
];

const NewsFeedPage = () => {
  const { activeTeam } = useActiveTeam();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode: NewsFeedMode =
    searchParams.get("mode") === "for_you" ? "for_you" : "latest";
  const [kinds, setKinds] = useState<ActivityKind[]>([]);
  const [collapsed, setCollapsed] = useState(false);
  const [includeBots, setIncludeBots] = useState(false);
  const [highlightedOnly, setHighlightedOnly] = useState(false);
  const [disagreementOnly, setDisagreementOnly] = useState(false);
  const [groupIDs, setGroupIDs] = useState<number[]>([]);
  const [briefingActive, setBriefingActive] = useState(false);
  const [activeSlideKey, setActiveSlideKey] = useState<string | null>(null);
  const feedRef = useRef<HTMLDivElement | null>(null);

  const handleModeChange = (next: NewsFeedMode) => {
    const params = new URLSearchParams(searchParams);
    if (next === "for_you") {
      params.set("mode", "for_you");
    } else {
      params.delete("mode");
    }
    setSearchParams(params, { replace: true });
  };

  const toggleKind = (key: ActivityKind | null) => {
    if (key === null) {
      setKinds([]);
    } else {
      setKinds((prev) =>
        prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
      );
    }
  };

  const { signals } = useFeedSignals();
  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const { data, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetNewsFeedActivityInfiniteQuery({
      mode,
      kinds,
      teamID: activeTeam?.id ?? null,
      groupIDs,
      includeBots,
      highlightedOnly,
      disagreementOnly,
      mutedOrigins: signals.muted_origins ?? [],
    });
  const firstPage = data?.pages[0];
  const pages = data?.pages;
  const totalItems = useMemo(
    () => (pages ?? []).reduce((sum, page) => sum + page.items.length, 0),
    [pages],
  );
  const { markSeen } = useFeedImpressions(feedRef, true, totalItems);

  const briefingSlides = useMemo<BriefingSlide[]>(() => {
    if (!pages?.length) return [];
    const objs = Object.assign({}, ...pages.map((page) => page.objs));
    const seen = new Set<string>();
    const slides: BriefingSlide[] = [];
    for (const page of pages) {
      for (const item of page.items) {
        const key = feedImpressionKey(item);
        if (!key || seen.has(key)) continue;
        seen.add(key);
        const obj = item.obj_id ? objs[item.obj_id] : undefined;
        slides.push({
          key,
          label: briefingLabel(item, obj),
          narration: buildItemNarration(item, obj),
        });
        if (slides.length >= 25) return slides;
      }
    }
    return slides;
  }, [pages]);

  const handleFocusSlide = useCallback(
    (key: string) => {
      setActiveSlideKey(key);
      markSeen(key, 4000);
      const root = feedRef.current;
      if (!root) return;
      const nodes = root.querySelectorAll<HTMLElement>("[data-impression-key]");
      for (const node of nodes) {
        if (node.getAttribute("data-impression-key") === key) {
          node.scrollIntoView({ behavior: "smooth", block: "nearest" });
          break;
        }
      }
    },
    [markSeen],
  );

  const handleStopBriefing = useCallback(() => {
    setBriefingActive(false);
    setActiveSlideKey(null);
  }, []);

  const speechSupported = isSpeechSupported();

  const rows: { key: ActivityKind | null; label: string }[] = [
    { key: null, label: "All" },
    ...KIND_LABELS.map(([key, label]) => ({ key, label })),
  ];

  const checkboxes = [
    {
      label: "Highlighted only",
      testId: "highlightedOnlyCheckbox",
      checked: highlightedOnly,
      onChange: setHighlightedOnly,
    },
    {
      label: "Classifiers disagree",
      testId: "disagreementOnlyCheckbox",
      checked: disagreementOnly,
      onChange: setDisagreementOnly,
    },
    {
      label: "Include bots & automated",
      testId: "includeBotsCheckbox",
      checked: includeBots,
      onChange: setIncludeBots,
    },
  ];

  return (
    <Box>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 1.5,
          mb: 2,
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Typography variant="h5" sx={{ fontWeight: 600 }}>
            News feed
          </Typography>
          <TeamBadge />
        </Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          {speechSupported && briefingSlides.length > 0 && (
            <Button
              secondary
              size="small"
              data-testid="voiceBriefingToggle"
              startIcon={<VolumeUpIcon fontSize="small" />}
              onClick={() => {
                if (briefingActive) {
                  handleStopBriefing();
                } else {
                  setBriefingActive(true);
                }
              }}
            >
              {briefingActive ? "Listening" : "Listen"}
            </Button>
          )}
          <SegmentedControl
            value={mode}
            options={MODE_OPTIONS}
            onChange={handleModeChange}
          />
        </Box>
      </Box>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: {
            xs: "minmax(0, 1fr)",
            md: "300px minmax(0, 1fr)",
          },
          alignItems: "start",
          gap: 2,
        }}
      >
        <Box
          sx={{
            display: "flex",
            flexDirection: "column",
            gap: 1,
            position: { md: "sticky" },
            top: { md: 80 },
          }}
        >
          <Paper sx={{ px: 1 }}>
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                px: 1,
                mb: 0.5,
              }}
            >
              <Typography variant="subtitle2">Activity</Typography>
              <Link
                component="button"
                variant="caption"
                color="textSecondary"
                underline="hover"
                onClick={() => setCollapsed((prev) => !prev)}
              >
                {collapsed ? "Expand all" : "Collapse all"}
              </Link>
            </Box>
            {rows.map(({ key, label }) => {
              const active = key === null ? !kinds.length : kinds.includes(key);
              return (
                <ButtonBase
                  key={key ?? "all"}
                  data-testid={`activityKind_${key ?? "all"}`}
                  onClick={() => toggleKind(key)}
                  sx={{
                    display: "flex",
                    justifyContent: "space-between",
                    width: "100%",
                    px: 1,
                    py: 0.5,
                    borderRadius: 1,
                    bgcolor: active ? "action.selected" : "transparent",
                    "&:hover": {
                      bgcolor: active ? "action.selected" : "action.hover",
                    },
                  }}
                >
                  <Typography
                    variant="body2"
                    color={active ? "textPrimary" : "textSecondary"}
                    sx={{ fontWeight: active ? 600 : 400 }}
                  >
                    {label}
                  </Typography>
                </ButtonBase>
              );
            })}
            <Divider sx={{ my: 1.5, mx: 1 }} />
            <Box
              sx={{
                px: 1,
                display: "flex",
                flexDirection: "column",
                gap: 1,
              }}
            >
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
              <Box sx={{ display: "flex", flexDirection: "column" }}>
                {checkboxes.map(({ label, testId, checked, onChange }) => (
                  <FormControlLabel
                    key={testId}
                    sx={{ ml: -0.5 }}
                    control={
                      <Checkbox
                        size="small"
                        checked={checked}
                        onChange={(event) => onChange(event.target.checked)}
                        data-testid={testId}
                      />
                    }
                    label={
                      <Typography variant="body2" color="textSecondary">
                        {label}
                      </Typography>
                    }
                  />
                ))}
              </Box>
              <SignalChips />
            </Box>
          </Paper>
          {firstPage && (
            <>
              <HighlightsCard page={firstPage} />
              <PredictionsCard page={firstPage} />
            </>
          )}
        </Box>
        <Box ref={feedRef} sx={{ minWidth: 0 }}>
          <VoiceBriefing
            active={briefingActive}
            slides={briefingSlides}
            onFocusSlide={handleFocusSlide}
            onStop={handleStopBriefing}
          />
          <ActivityFeed
            pages={data?.pages}
            linkAuthor
            ranked={mode === "for_you"}
            autoLoad
            collapsed={collapsed}
            hasNextPage={hasNextPage}
            isFetchingNextPage={isFetchingNextPage}
            onFetchNextPage={() => fetchNextPage()}
            emptyMessage="No recent activity."
            renderActions={(item, obj) => <PostActions item={item} obj={obj} />}
            getItemKey={feedImpressionKey}
            activeItemKey={activeSlideKey}
          />
        </Box>
      </Box>
    </Box>
  );
};

export default NewsFeedPage;
