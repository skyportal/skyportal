/**
 * Header dropdown that sets the active team (a per-user preference). Switching
 * teams re-scopes team-aware widgets (e.g. the News Feed) and gives this button
 * the team's color and logo. It is a view control only: it never changes what
 * data the user can access.
 */
import { useEffect, useState } from "react";

import GroupsIcon from "@mui/icons-material/Groups";
import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Divider from "@mui/material/Divider";
import FormControl from "@mui/material/FormControl";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import type { SelectChangeEvent } from "@mui/material/Select";
import Tooltip from "@mui/material/Tooltip";
import useMediaQuery from "@mui/material/useMediaQuery";

import { useUpdateUserPreferencesMutation } from "../../ducks/profile";
import type { Team } from "../../ducks/teams";
import { useActiveTeam, useGetTeamsQuery } from "../../ducks/teams";

const ColorDot = ({ color }: { color?: string | null }) => (
  <span
    style={{
      display: "inline-block",
      width: 10,
      height: 10,
      borderRadius: "50%",
      marginRight: 8,
      flex: "0 0 auto",
      backgroundColor: color || "#9b9a9a",
    }}
  />
);

const TeamLogo = ({ team }: { team: Team }) => (
  <Avatar
    src={team.logo_url ?? undefined}
    alt={team.name}
    sx={{
      width: 26,
      height: 26,
      p: "2px",
      color: "common.black",
      bgcolor: "common.white",
      "& .MuiAvatar-img": { objectFit: "contain" },
    }}
  />
);

const TeamSwitcher = () => {
  const { data: teams } = useGetTeamsQuery();
  const { activeTeamId, activeTeam } = useActiveTeam();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const downLg = useMediaQuery((theme: any) => theme.breakpoints.down("lg"));
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);

  const teamColor = activeTeam?.primary_color;
  const background = activeTeam?.background_url;

  useEffect(() => {
    if (!background) return undefined;
    const styleEl = document.head.appendChild(document.createElement("style"));
    styleEl.textContent = `body { background-image: url("${background}") !important; }`;
    return () => styleEl.remove();
  }, [background]);

  if (!teams || teams.length === 0) {
    return null;
  }

  const selectTeam = (id: number | null) => {
    updateUserPreferences({ activeTeam: id });
    setAnchorEl(null);
  };

  const handleChange = (event: SelectChangeEvent) => {
    const value = event.target.value;
    selectTeam(value === "" ? null : Number(value));
  };

  const teamLabel = (team: Team | null) => {
    if (team === null) {
      return (
        <>
          <GroupsIcon sx={{ width: 20, height: 20, mr: 1, color: "inherit" }} />
          All Teams
        </>
      );
    }
    return (
      <>
        {team.logo_url ? (
          <Box sx={{ mr: 1 }}>
            <TeamLogo team={team} />
          </Box>
        ) : (
          <ColorDot color={team.primary_color ?? null} />
        )}
        {team.name}
      </>
    );
  };

  if (downLg) {
    return (
      <>
        <Tooltip title={`Team: ${activeTeam?.name ?? "All Teams"}`}>
          <IconButton
            size="small"
            onClick={(event) => setAnchorEl(event.currentTarget)}
            data-testid="teamSwitcher"
            sx={(theme) =>
              teamColor
                ? {
                    color: theme.palette.getContrastText(teamColor),
                    backgroundColor: teamColor,
                    "&:hover": {
                      backgroundColor: teamColor,
                      filter: "brightness(1.1)",
                    },
                  }
                : {}
            }
          >
            {activeTeam?.logo_url ? (
              <TeamLogo team={activeTeam} />
            ) : (
              <GroupsIcon color={teamColor ? "inherit" : "secondary"} />
            )}
          </IconButton>
        </Tooltip>
        <Menu
          anchorEl={anchorEl}
          open={Boolean(anchorEl)}
          onClose={() => setAnchorEl(null)}
        >
          <MenuItem
            selected={activeTeamId === null}
            onClick={() => selectTeam(null)}
          >
            {teamLabel(null)}
          </MenuItem>
          <Divider />
          {teams.map((team) => (
            <MenuItem
              key={team.id}
              selected={team.id === activeTeamId}
              onClick={() => selectTeam(team.id)}
            >
              {teamLabel(team)}
            </MenuItem>
          ))}
        </Menu>
      </>
    );
  }

  return (
    <FormControl size="small" data-testid="teamSwitcher">
      <Select
        value={activeTeamId != null ? String(activeTeamId) : ""}
        onChange={handleChange}
        displayEmpty
        variant="outlined"
        sx={(theme) => ({
          color: teamColor ? theme.palette.getContrastText(teamColor) : "white",
          minWidth: 150,
          height: 36,
          borderRadius: "0.5rem",
          backgroundColor: teamColor || "rgba(255,255,255,0.12)",
          transition: "background-color 0.2s, filter 0.2s",
          "&:hover": teamColor
            ? { filter: "brightness(1.1)" }
            : { backgroundColor: "rgba(255,255,255,0.22)" },
          ".MuiOutlinedInput-notchedOutline": { border: "none" },
          ".MuiSvgIcon-root": { color: "inherit" },
          ".MuiSelect-select": {
            display: "flex",
            alignItems: "center",
            py: 0.5,
            fontSize: "0.9rem",
            fontWeight: "bold",
          },
        })}
        renderValue={() => (
          <Box sx={{ display: "flex", alignItems: "center" }}>
            {activeTeam && !activeTeam.logo_url
              ? activeTeam.name
              : teamLabel(activeTeam)}
          </Box>
        )}
      >
        <MenuItem value="">{teamLabel(null)}</MenuItem>
        <Divider />
        {teams.map((team) => (
          <MenuItem key={team.id} value={String(team.id)}>
            {teamLabel(team)}
          </MenuItem>
        ))}
      </Select>
    </FormControl>
  );
};

export default TeamSwitcher;
