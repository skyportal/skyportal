import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import LocalFireDepartmentIcon from "@mui/icons-material/LocalFireDepartment";

import Paper from "../Paper";
import SearchableSelect from "../SearchableSelect";
import SegmentedControl from "../SegmentedControl";
import { ACTIVITY_LABELS, ActivityFeed } from "../user/ProfileActivity";
import { TeamBadge } from "../widget/WidgetCard";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  NewsFeedMode,
  useGetNewsFeedActivityInfiniteQuery,
  useHypeSourceMutation,
  useUnhypeSourceMutation,
} from "../../ducks/newsFeed";
import { useActiveTeam } from "../../ducks/teams";
import type { ActivityKind } from "../../ducks/users";

const MODE_OPTIONS: readonly { value: NewsFeedMode; label: string }[] = [
  { value: "for_you", label: "For you" },
  { value: "latest", label: "Latest" },
];

const ALL_KINDS: ActivityKind[] = ACTIVITY_LABELS.map(([key]) => key);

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
  const [groupIDs, setGroupIDs] = useState<number[]>([]);
  const [mutedOrigins, setMutedOrigins] = useState<string[]>(loadMutedOrigins);

  const [hypeSource] = useHypeSourceMutation();
  const [unhypeSource] = useUnhypeSourceMutation();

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
        <SegmentedControl
          value={mode}
          options={MODE_OPTIONS}
          onChange={handleModeChange}
        />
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
        <Paper sx={{ px: 1.5, position: { md: "sticky" }, top: { md: 80 } }}>
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              mb: 0.5,
            }}
          >
            <Typography variant="subtitle2">Show</Typography>
            <Box sx={{ display: "flex", gap: 1 }}>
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
          </Box>
          <Box sx={{ display: "flex", flexDirection: "column" }}>
            {ACTIVITY_LABELS.map(([key, label]) => (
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
              <Tooltip key={key} placement="right" title={tooltip}>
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
            {hypeBudget && (
              <Typography
                variant="caption"
                color="textSecondary"
                data-testid="hypeBudgetLabel"
              >
                {hypeBudget.remaining} of {hypeBudget.limit} weekly hypes left
              </Typography>
            )}
            <SearchableSelect
              multiple
              id="newsFeedActivityGroups"
              label="Filter by group"
              options={groups}
              getOptionLabel={(group: any) => group.name}
              isOptionEqualToValue={(a: any, b: any) => a.id === b.id}
              value={groups.filter((group: any) => groupIDs.includes(group.id))}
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
                    />
                  ))}
                </Box>
              </Box>
            )}
          </Box>
        </Paper>
        <ActivityFeed
          pages={data?.pages}
          linkAuthor
          showMediaWithComments
          collapseBurstRuns
          ranked={mode === "for_you"}
          autoLoad
          collapsed={collapsed}
          isFetching={isFetching}
          hasNextPage={hasNextPage}
          isFetchingNextPage={isFetchingNextPage}
          onFetchNextPage={() => fetchNextPage()}
          onToggleHype={handleToggleHype}
          hypeRemaining={hypeBudget?.remaining}
          hypeLimit={hypeBudget?.limit}
          onMuteOrigin={handleMuteOrigin}
          emptyMessage="No recent activity."
        />
      </Box>
    </Box>
  );
};

export default NewsFeedPage;
