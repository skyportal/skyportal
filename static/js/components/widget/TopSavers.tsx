import { useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import CloseIcon from "@mui/icons-material/Close";
import SearchIcon from "@mui/icons-material/Search";

import UserAvatar from "../user/UserAvatar";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import { TopSaversMode, useGetTopSaversQuery } from "../../ducks/topSavers";
import { useActiveTeam } from "../../ducks/teams";
import WidgetCard, { WidgetEmpty, muted } from "./WidgetCard";
import WidgetPrefsDialog from "./WidgetPrefsDialog";
import WidgetLoading from "./WidgetLoading";
import TimespanSelect from "./TimespanSelect";

const defaultPrefs = {
  maxNumSavers: "100",
  sinceDaysAgo: "7",
  candidatesOnly: true,
  mode: "savers" as TopSaversMode,
};

const medals: Record<number, [string, string, string]> = {
  1: ["#FFE48A", "#D4A017", "#8A6508"],
  2: ["#F4F6F8", "#AEB4BA", "#5F666D"],
  3: ["#F2C49B", "#C07A3E", "#6E3F17"],
};

const RankBadge = ({ rank }: { rank: number }) => {
  const medal = medals[rank];
  return (
    <Box
      sx={{
        width: 26,
        height: 26,
        borderRadius: "50%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        fontSize: "0.75rem",
        fontWeight: 700,
        flexShrink: 0,
        fontVariantNumeric: "tabular-nums",
        ...(medal
          ? {
              color: medal[2],
              background: `radial-gradient(circle at 30% 30%, ${medal[0]}, ${medal[1]} 70%)`,
              boxShadow: `0 0 0 2px ${medal[1]}55, 0 2px 4px rgba(0, 0, 0, 0.2)`,
            }
          : { color: "text.secondary" }),
      }}
    >
      {rank}
    </Box>
  );
};

const matches = (saver: any, query: string) =>
  [saver.author.username, saver.author.first_name, saver.author.last_name].some(
    (field) => field?.toLowerCase().includes(query),
  );

interface SaverSearchProps {
  query: string;
  onChange: (query: string) => void;
  onClose: () => void;
}

const SaverSearch = ({ query, onChange, onClose }: SaverSearchProps) => (
  <InputBase
    id="topSaversSearch"
    placeholder="Search users"
    autoFocus
    fullWidth
    value={query}
    onChange={(event) => onChange(event.target.value)}
    onKeyDown={(event) => event.key === "Escape" && onClose()}
    onBlur={() => !query && onClose()}
    startAdornment={
      <SearchIcon sx={{ fontSize: "1rem", color: muted(0.5), mr: 0.75 }} />
    }
    sx={{ fontSize: "0.875rem", cursor: "text" }}
  />
);

const TopSaversList = ({
  savers,
  query,
  unitLabel,
}: {
  savers: any[];
  query: string;
  unitLabel: string;
}) => {
  const visible = savers.filter((saver) =>
    matches(saver, query.trim().toLowerCase()),
  );

  if (!visible.length) {
    return <WidgetEmpty>No matching users.</WidgetEmpty>;
  }

  return (
    <>
      {visible.map((saver: any) => (
        <Box
          key={saver.author.username}
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 1.5,
            py: 0.75,
            px: 1,
            mx: -1,
            borderRadius: 2,
            "&:hover": { bgcolor: muted(0.05) },
          }}
        >
          <RankBadge rank={saver.rank} />
          <UserAvatar
            size={30}
            userId={saver.author.id}
            firstName={saver.author.first_name}
            lastName={saver.author.last_name}
            username={saver.author.username}
            gravatarUrl={saver.author.gravatar_url}
            isBot={saver.author?.is_bot || false}
          />
          <Link
            component={RouterLink}
            to={`/user/${saver.author.id}`}
            variant="body2"
            color="inherit"
            noWrap
            sx={{ flex: 1, minWidth: 0, fontWeight: 500 }}
          >
            {saver.author.username}
          </Link>
          <Typography
            variant="body2"
            sx={{
              fontWeight: 600,
              fontVariantNumeric: "tabular-nums",
              whiteSpace: "nowrap",
            }}
          >
            {saver.count ?? saver.saves ?? saver.classifications}
            <Typography
              component="span"
              variant="caption"
              color="text.secondary"
              sx={{ ml: 0.5 }}
            >
              {unitLabel}
            </Typography>
          </Typography>
        </Box>
      ))}
    </>
  );
};

const TopSavers = () => {
  const { activeTeam } = useActiveTeam();
  const { data: profile } = useGetProfileQuery();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const prefs = {
    ...defaultPrefs,
    ...((profile?.preferences as any)?.topSavers ?? {}),
  };
  const mode: TopSaversMode =
    prefs.mode === "classifiers" ? "classifiers" : "savers";
  const { data: savers, isLoading } = useGetTopSaversQuery(
    activeTeam || mode !== "savers"
      ? {
          ...(activeTeam ? { teamID: activeTeam.id } : {}),
          ...(mode !== "savers" ? { mode } : {}),
        }
      : undefined,
  );
  const saversTitle = prefs.candidatesOnly ? "Top scanners" : "Top savers";
  const title = mode === "classifiers" ? "Top classifiers" : saversTitle;
  const unitLabel = mode === "classifiers" ? "classified" : "saved";
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState("");
  const closeSearch = () => {
    setSearchOpen(false);
    setQuery("");
  };

  return (
    <WidgetCard
      title={title}
      heading={
        searchOpen ? (
          <SaverSearch
            query={query}
            onChange={setQuery}
            onClose={closeSearch}
          />
        ) : undefined
      }
      teamScoped={!searchOpen}
      actions={
        <>
          <Box
            sx={{
              display: "inline-flex",
              p: 0.25,
              borderRadius: 999,
              bgcolor: "action.hover",
            }}
          >
            {(
              [
                ["savers", prefs.candidatesOnly ? "Scanners" : "Savers"],
                ["classifiers", "Classifiers"],
              ] as const
            ).map(([value, label]) => (
              <ButtonBase
                key={value}
                data-testid={`topSaversMode_${value}`}
                onClick={() => {
                  if (mode !== value) {
                    updateUserPreferences({
                      topSavers: { ...prefs, mode: value },
                    });
                  }
                }}
                sx={{
                  px: 1,
                  py: 0.25,
                  borderRadius: 999,
                  fontSize: "0.7rem",
                  fontWeight: mode === value ? 700 : 500,
                  color: mode === value ? "text.primary" : "text.secondary",
                  bgcolor: mode === value ? "background.paper" : "transparent",
                }}
              >
                {label}
              </ButtonBase>
            ))}
          </Box>
          {searchOpen || savers?.length ? (
            <Tooltip title={searchOpen ? "Close search" : "Search users"}>
              <IconButton
                id="topSaversSearchButton"
                size="small"
                aria-label={searchOpen ? "Close search" : "Search users"}
                // Keep focus in the field so its blur doesn't close it first.
                onMouseDown={(event) => event.preventDefault()}
                onClick={() =>
                  searchOpen ? closeSearch() : setSearchOpen(true)
                }
                sx={{ color: "text.secondary" }}
              >
                {searchOpen ? (
                  <CloseIcon fontSize="small" />
                ) : (
                  <SearchIcon fontSize="small" />
                )}
              </IconButton>
            </Tooltip>
          ) : null}
          <TimespanSelect
            value={prefs.sinceDaysAgo}
            onChange={(sinceDaysAgo) =>
              updateUserPreferences({ topSavers: { ...prefs, sinceDaysAgo } })
            }
            testIdPrefix="topSavers"
          />
          <WidgetPrefsDialog
            initialValues={
              mode === "classifiers"
                ? { maxNumSavers: prefs.maxNumSavers }
                : {
                    maxNumSavers: prefs.maxNumSavers,
                    candidatesOnly: prefs.candidatesOnly,
                  }
            }
            stateBranchName="topSavers"
            title={title}
            onSubmit={(next: any) =>
              updateUserPreferences({
                topSavers: { ...prefs, ...(next?.topSavers ?? {}) },
              })
            }
          />
        </>
      }
    >
      {isLoading ? (
        <WidgetLoading />
      ) : !savers?.length ? (
        <WidgetEmpty>
          {mode === "classifiers"
            ? "No classifications in this period."
            : "No saves in this period."}
        </WidgetEmpty>
      ) : (
        <TopSaversList savers={savers} query={query} unitLabel={unitLabel} />
      )}
    </WidgetCard>
  );
};

export default TopSavers;
