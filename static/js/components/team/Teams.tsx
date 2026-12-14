/**
 * Teams management page: create teams from existing groups, give each a color,
 * logo, and background, and edit/delete them. A team is an organizational layer
 * over groups; it never changes data visibility.
 */
import React, { useState } from "react";

import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";
import DeleteIcon from "@mui/icons-material/Delete";
import EditIcon from "@mui/icons-material/Edit";
import Grid from "@mui/material/Grid";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { makeStyles } from "tss-react/mui";

import Button from "../Button";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetProfileQuery } from "../../ducks/profile";
import {
  useAddTeamMutation,
  useDeleteTeamMutation,
  useGetTeamsQuery,
  useUpdateTeamMutation,
} from "../../ducks/teams";
import type { Team } from "../../ducks/teams";
import SearchableValueSelect from "../SearchableValueSelect";

const useStyles = makeStyles()(() => ({
  container: {
    padding: "1rem",
    margin: "1rem 0",
  },
  chips: {
    display: "flex",
    flexWrap: "wrap",
  },
  teamCard: {
    padding: "0.75rem 1rem",
    display: "flex",
    flexDirection: "column",
    gap: "0.4rem",
    height: "100%",
  },
  teamHeader: {
    display: "flex",
    alignItems: "center",
    gap: "0.6rem",
  },
}));

const TEAM_FEATURES = [
  { value: "annotation_explorer", label: "Annotation explorer" },
  { value: "observation_log", label: "Observation log" },
  { value: "2mass", label: "2MASS cutout" },
];

const teamForm = (team?: Team) => ({
  name: team?.name ?? "",
  nickname: team?.nickname ?? "",
  description: team?.description ?? "",
  primary_color: team?.primary_color ?? "#457b9d",
  secondary_color: team?.secondary_color ?? "#a8dadc",
  logo_url: team?.logo_url ?? "",
  background_url: team?.background_url ?? "",
  features: team?.features ?? [],
  group_ids: (team?.groups ?? []).map((g) => g.id),
});

const SectionLabel = ({ children }: { children: React.ReactNode }) => (
  <Typography
    variant="overline"
    color="text.secondary"
    sx={{ fontWeight: 600, lineHeight: 1, mt: 1 }}
  >
    {children}
  </Typography>
);

const ColorField = ({
  label,
  name,
  value,
  onChange,
}: {
  label: string;
  name: string;
  value: string;
  onChange: (event: React.ChangeEvent<HTMLInputElement>) => void;
}) => (
  <Box
    component="label"
    sx={{
      position: "relative",
      display: "flex",
      alignItems: "center",
      gap: 1.5,
      px: 1.5,
      py: 0.75,
      flex: 1,
      border: 1,
      borderColor: "divider",
      borderRadius: 1,
      cursor: "pointer",
      "&:hover": { borderColor: "text.primary" },
    }}
  >
    <Box
      sx={{
        width: 24,
        height: 24,
        borderRadius: "50%",
        bgcolor: value,
        border: 1,
        borderColor: "divider",
      }}
    />
    <Box>
      <Typography variant="body2">{label}</Typography>
      <Typography variant="caption" color="text.secondary">
        {value}
      </Typography>
    </Box>
    <input
      type="color"
      name={name}
      value={value}
      onChange={onChange}
      style={{ position: "absolute", inset: 0, opacity: 0, cursor: "pointer" }}
    />
  </Box>
);

const TeamDialog = ({
  team,
  open,
  onClose,
}: {
  team?: Team;
  open: boolean;
  onClose: () => void;
}) => {
  const { data: groupsData } = useGetGroupsQuery();
  const [addTeam] = useAddTeamMutation();
  const [updateTeam] = useUpdateTeamMutation();
  const [form, setForm] = useState(() => teamForm(team));

  const handleChange = (event: any) => {
    const { name, value } = event.target;
    setForm((prev) => ({ ...prev, [name]: value }));
  };

  // Read an uploaded logo as a data URI so it can be stored in `logo_url`
  // without a separate file-storage endpoint.
  const handleLogoFile = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () =>
      setForm((prev) => ({ ...prev, logo_url: String(reader.result) }));
    reader.readAsDataURL(file);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      if (team) {
        await updateTeam({ teamID: team.id, form_data: form }).unwrap();
      } else {
        await addTeam(form).unwrap();
      }
      onClose();
    } catch {
      // error notification handled by the API layer
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      slotProps={{
        paper: { component: "form", onSubmit: handleSubmit } as any,
        transition: { onEnter: () => setForm(teamForm(team)) },
      }}
    >
      <DialogTitle
        component="div"
        sx={{ display: "flex", alignItems: "center", gap: 1.5 }}
      >
        <Avatar
          src={form.logo_url || undefined}
          sx={{ width: 44, height: 44, bgcolor: form.primary_color }}
        >
          {(form.name || "?").charAt(0).toUpperCase()}
        </Avatar>
        <Box sx={{ flexGrow: 1 }}>
          <Typography variant="h6">
            {team ? `Edit ${team.name}` : "New team"}
          </Typography>
          {team ? null : (
            <Typography variant="body2" color="text.secondary">
              A shared home, feed and look for the groups a collaboration works
              across. It does not change who can see what.
            </Typography>
          )}
        </Box>
        <IconButton aria-label="close" onClick={onClose}>
          <CloseIcon />
        </IconButton>
      </DialogTitle>
      <DialogContent
        dividers
        sx={{ display: "flex", flexDirection: "column", gap: 2 }}
      >
        <SectionLabel>Identity</SectionLabel>
        <Box sx={{ display: "flex", gap: 2 }}>
          <TextField
            size="small"
            label="Name"
            name="name"
            value={form.name}
            onChange={handleChange}
            required
            fullWidth
          />
          <TextField
            size="small"
            label="Nickname"
            name="nickname"
            value={form.nickname}
            onChange={handleChange}
            fullWidth
          />
        </Box>
        <TextField
          size="small"
          label="Description"
          name="description"
          value={form.description}
          onChange={handleChange}
          multiline
          minRows={2}
          fullWidth
        />
        <SectionLabel>Appearance</SectionLabel>
        <Box sx={{ display: "flex", gap: 2 }}>
          <ColorField
            label="Primary color"
            name="primary_color"
            value={form.primary_color}
            onChange={handleChange}
          />
          <ColorField
            label="Accent color"
            name="secondary_color"
            value={form.secondary_color}
            onChange={handleChange}
          />
        </Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <TextField
            size="small"
            label="Logo URL"
            name="logo_url"
            value={form.logo_url}
            onChange={handleChange}
            placeholder="/static/images/team_logos/ZTF.png"
            fullWidth
          />
          <Button
            secondary
            component="label"
            size="small"
            sx={{ flexShrink: 0 }}
          >
            Upload
            <input
              type="file"
              accept="image/*"
              hidden
              onChange={handleLogoFile}
            />
          </Button>
        </Box>
        <TextField
          size="small"
          label="Background URL"
          name="background_url"
          value={form.background_url}
          onChange={handleChange}
          fullWidth
        />
        <SectionLabel>Groups and views</SectionLabel>
        <SearchableValueSelect
          id="teamGroupsSelect"
          label="Groups"
          multiple
          fullWidth
          options={groupsData?.userAccessible ?? []}
          value={form.group_ids}
          onChange={(ids: number[]) =>
            setForm((prev) => ({ ...prev, group_ids: ids }))
          }
        />
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 1,
          }}
        >
          <Typography variant="body2" color="text.secondary" sx={{ mr: 0.5 }}>
            Extra views
          </Typography>
          {TEAM_FEATURES.map((feature) => {
            const selected = form.features.includes(feature.value);
            return (
              <Chip
                key={feature.value}
                label={feature.label}
                color={selected ? "primary" : "default"}
                variant={selected ? "filled" : "outlined"}
                onClick={() =>
                  setForm((prev) => ({
                    ...prev,
                    features: selected
                      ? prev.features.filter((value) => value !== feature.value)
                      : [...prev.features, feature.value],
                  }))
                }
              />
            );
          })}
        </Box>
      </DialogContent>
      <DialogActions sx={{ px: 3, py: 2 }}>
        <Button secondary onClick={onClose}>
          Cancel
        </Button>
        <Button primary type="submit">
          {team ? "Save" : "Create team"}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

const TeamCard = ({ team, canManage }: { team: Team; canManage: boolean }) => {
  const { classes } = useStyles();
  const [deleteTeam] = useDeleteTeamMutation();
  const [editing, setEditing] = useState(false);

  return (
    <Paper className={classes.teamCard}>
      <TeamDialog
        team={team}
        open={editing}
        onClose={() => setEditing(false)}
      />
      <div className={classes.teamHeader}>
        {team.logo_url ? (
          <Avatar src={team.logo_url} alt={team.name} />
        ) : (
          <span
            style={{
              width: 16,
              height: 16,
              borderRadius: "50%",
              backgroundColor: team.primary_color || "#9b9a9a",
            }}
          />
        )}
        <Typography variant="h6">{team.name}</Typography>
        {canManage ? (
          <Box sx={{ display: "flex", gap: "0.25rem", ml: "auto" }}>
            <Tooltip title="Edit team">
              <IconButton
                size="small"
                onClick={() => setEditing(true)}
                data-testid={`editTeam_${team.id}`}
              >
                <EditIcon fontSize="small" />
              </IconButton>
            </Tooltip>
            <Tooltip title="Delete team">
              <IconButton
                size="small"
                color="error"
                onClick={() => {
                  if (window.confirm(`Delete team "${team.name}"?`)) {
                    deleteTeam(team.id);
                  }
                }}
                data-testid={`deleteTeam_${team.id}`}
              >
                <DeleteIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          </Box>
        ) : null}
      </div>
      {team.description ? (
        <Typography variant="body2">{team.description}</Typography>
      ) : null}
      <Typography variant="caption">
        {(team.groups ?? []).length} group(s) ·{" "}
        {team.num_members ?? (team.users ?? []).length} member(s)
      </Typography>
      <div className={classes.chips}>
        {(team.groups ?? []).map((g) => (
          <Chip key={g.id} size="small" label={g.name} sx={{ m: 0.25 }} />
        ))}
      </div>
      {team.features?.length ? (
        <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap" }}>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ fontWeight: 600, mr: 0.5 }}
          >
            Views
          </Typography>
          {TEAM_FEATURES.filter((feature) =>
            team.features?.includes(feature.value),
          ).map((feature) => (
            <Chip
              key={feature.value}
              size="small"
              variant="outlined"
              label={feature.label}
              sx={{ m: 0.25 }}
            />
          ))}
        </Box>
      ) : null}
    </Paper>
  );
};

const Teams = () => {
  const { classes } = useStyles();
  const { data: teams } = useGetTeamsQuery();
  const { data: profile } = useGetProfileQuery();
  const permissions = profile?.permissions ?? [];
  const canManage =
    permissions.includes("Manage teams") ||
    permissions.includes("System admin");
  const [creating, setCreating] = useState(false);
  const [search, setSearch] = useState("");

  const query = search.trim().toLowerCase();
  const shownTeams = (teams ?? []).filter((team) =>
    [
      team.name,
      team.nickname,
      team.description,
      ...(team.groups ?? []).map((group) => group.name),
    ].some((value) => value?.toLowerCase().includes(query)),
  );

  return (
    <div className={classes.container}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 2 }}>
        <Typography variant="h4" sx={{ flexGrow: 1, fontWeight: 600 }}>
          Teams
        </Typography>
        <TextField
          size="small"
          placeholder="Search teams"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        {canManage ? (
          <Tooltip title="New team">
            <IconButton
              onClick={() => setCreating(true)}
              data-testid="newTeamButton"
              sx={{
                bgcolor: "primary.main",
                color: "primary.contrastText",
                "&:hover": { bgcolor: "primary.dark" },
              }}
            >
              <AddIcon />
            </IconButton>
          </Tooltip>
        ) : null}
      </Box>
      <TeamDialog open={creating} onClose={() => setCreating(false)} />
      <Grid container spacing={2}>
        {shownTeams.map((team) => (
          <Grid key={team.id} size={{ xs: 12, sm: 6, md: 4 }}>
            <TeamCard team={team} canManage={canManage} />
          </Grid>
        ))}
      </Grid>
    </div>
  );
};

export default Teams;
