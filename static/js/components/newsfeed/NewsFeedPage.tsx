import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Checkbox from "@mui/material/Checkbox";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import Paper from "../Paper";
import SearchableSelect from "../SearchableSelect";
import SegmentedControl from "../SegmentedControl";
import { ACTIVITY_LABELS, ActivityFeed } from "../user/ProfileActivity";
import { TeamBadge } from "../widget/WidgetCard";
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

const NewsFeedPage = () => {
  const { activeTeam } = useActiveTeam();
  const [searchParams, setSearchParams] = useSearchParams();
  const mode: NewsFeedMode =
    searchParams.get("mode") === "for_you" ? "for_you" : "latest";
  const [kind, setKind] = useState<ActivityKind | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [includeBots, setIncludeBots] = useState(false);
  const [groupIDs, setGroupIDs] = useState<number[]>([]);

  const handleModeChange = (next: NewsFeedMode) => {
    const params = new URLSearchParams(searchParams);
    if (next === "for_you") {
      params.set("mode", "for_you");
    } else {
      params.delete("mode");
    }
    setSearchParams(params, { replace: true });
  };

  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const { data, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetNewsFeedActivityInfiniteQuery({
      mode,
      kind,
      teamID: activeTeam?.id ?? null,
      groupIDs,
      includeBots,
    });

  const rows: { key: ActivityKind | null; label: string }[] = [
    { key: null, label: "All" },
    ...ACTIVITY_LABELS.map(([key, label]) => ({ key, label })),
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
        <Paper sx={{ px: 1, position: { md: "sticky" }, top: { md: 80 } }}>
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
            const active = kind === key;
            return (
              <ButtonBase
                key={key ?? "all"}
                data-testid={`activityKind_${key ?? "all"}`}
                onClick={() => setKind(key)}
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
              value={groups.filter((group: any) => groupIDs.includes(group.id))}
              onChange={(_e: any, selected: any[]) =>
                setGroupIDs(selected.map((group: any) => group.id))
              }
              filterSelectedOptions
            />
            <FormControlLabel
              sx={{ ml: -0.5 }}
              control={
                <Checkbox
                  size="small"
                  checked={includeBots}
                  onChange={(event) => setIncludeBots(event.target.checked)}
                  data-testid="includeBotsCheckbox"
                />
              }
              label={
                <Typography variant="body2" color="textSecondary">
                  Include bots &amp; automated
                </Typography>
              }
            />
          </Box>
        </Paper>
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
        />
      </Box>
    </Box>
  );
};

export default NewsFeedPage;
