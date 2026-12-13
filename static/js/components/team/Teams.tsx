/**
 * Teams management page: create teams from existing groups, give each a color,
 * logo, and background, and edit/delete them. A team is an organizational layer
 * over groups; it never changes data visibility.
 */
import React, { useState } from "react";

import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import AddIcon from "@mui/icons-material/Add";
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

const useStyles = makeStyles()((theme) => ({
  container: {
    padding: "1rem",
    margin: "1rem 0",
  },
  field: {
    width: "100%",
    marginBottom: theme.spacing(2),
  },
  formControl: {
    margin: `${theme.spacing(1)} 0`,
    width: "100%",
  },
  chips: {
    display: "flex",
    flexWrap: "wrap",
  },
  colorRow: {
    display: "flex",
    gap: "1rem",
    alignItems: "center",
    marginBottom: theme.spacing(2),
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

const emptyForm = {
  name: "",
  nickname: "",
  description: "",
  primary_color: "#457b9d",
  secondary_color: "#a8dadc",
  logo_url: "",
  background_url: "",
  features: [] as string[],
  group_ids: [] as number[],
};

const TeamForm = ({ team, onDone }: { team?: Team; onDone?: () => void }) => {
  const { classes } = useStyles();
  const { data: groupsData } = useGetGroupsQuery();
  const [addTeam] = useAddTeamMutation();
  const [updateTeam] = useUpdateTeamMutation();

  const accessibleGroups = groupsData?.userAccessible ?? [];

  const [form, setForm] = useState({
    ...emptyForm,
    ...(team
      ? {
          name: team.name ?? "",
          nickname: team.nickname ?? "",
          description: team.description ?? "",
          primary_color: team.primary_color ?? "#457b9d",
          secondary_color: team.secondary_color ?? "#a8dadc",
          logo_url: team.logo_url ?? "",
          background_url: team.background_url ?? "",
          features: team.features ?? [],
          group_ids: (team.groups ?? []).map((g) => g.id),
        }
      : {}),
  });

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
        setForm(emptyForm);
      }
      onDone?.();
    } catch {
      // error notification handled by the API layer
    }
  };

  return (
    <form onSubmit={handleSubmit}>
      <Box>
        <TextField
          label="Team Name"
          name="name"
          value={form.name}
          onChange={handleChange}
          className={classes.field}
          required
        />
      </Box>
      <Box>
        <TextField
          label="Nickname"
          name="nickname"
          value={form.nickname}
          onChange={handleChange}
          className={classes.field}
        />
      </Box>
      <Box>
        <TextField
          label="Description"
          name="description"
          value={form.description}
          onChange={handleChange}
          className={classes.field}
        />
      </Box>
      <div className={classes.colorRow}>
        <TextField
          label="Primary color"
          name="primary_color"
          type="color"
          value={form.primary_color}
          onChange={handleChange}
          sx={{ width: "8rem" }}
        />
        <TextField
          label="Accent color"
          name="secondary_color"
          type="color"
          value={form.secondary_color}
          onChange={handleChange}
          sx={{ width: "8rem" }}
        />
      </div>
      <Box sx={{ display: "flex", alignItems: "center", gap: "1rem" }}>
        <TextField
          label="Logo URL"
          name="logo_url"
          value={form.logo_url}
          onChange={handleChange}
          className={classes.field}
          placeholder="/static/images/team_logos/ZTF.png"
        />
        {form.logo_url ? (
          <Avatar src={form.logo_url} alt="logo preview" />
        ) : null}
        <Button
          secondary
          component="label"
          size="small"
          sx={{ flexShrink: 0, mb: 2 }}
        >
          Upload logo
          <input
            type="file"
            accept="image/*"
            hidden
            onChange={handleLogoFile}
          />
        </Button>
      </Box>
      <Box>
        <TextField
          label="Background URL"
          name="background_url"
          value={form.background_url}
          onChange={handleChange}
          className={classes.field}
        />
      </Box>
      <Box>
        <SearchableValueSelect
          id="teamGroupsSelect"
          label="Groups"
          multiple
          options={accessibleGroups}
          value={form.group_ids}
          onChange={(ids: number[]) =>
            setForm((prev) => ({ ...prev, group_ids: ids }))
          }
          className={classes.formControl}
        />
      </Box>
      <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap" }}>
        <Typography variant="body2" color="text.secondary" sx={{ mr: 1 }}>
          Extra views
        </Typography>
        {TEAM_FEATURES.map((feature) => (
          <FormControlLabel
            key={feature.value}
            label={<Typography variant="body2">{feature.label}</Typography>}
            control={
              <Checkbox
                size="small"
                checked={form.features.includes(feature.value)}
                onChange={(event) =>
                  setForm((prev) => ({
                    ...prev,
                    features: event.target.checked
                      ? [...prev.features, feature.value]
                      : prev.features.filter(
                          (value) => value !== feature.value,
                        ),
                  }))
                }
              />
            }
          />
        ))}
      </Box>
      <Box
        sx={{
          display: "flex",
          justifyContent: "flex-end",
          gap: "0.5rem",
          mt: 1,
        }}
      >
        {onDone ? (
          <Button secondary onClick={onDone}>
            Cancel
          </Button>
        ) : null}
        <Button primary type="submit">
          {team ? "Save Changes" : "Create Team"}
        </Button>
      </Box>
    </form>
  );
};

const TeamCard = ({ team, canManage }: { team: Team; canManage: boolean }) => {
  const { classes } = useStyles();
  const [deleteTeam] = useDeleteTeamMutation();
  const [editing, setEditing] = useState(false);

  return (
    <Paper className={classes.teamCard}>
      <Dialog
        open={editing}
        onClose={() => setEditing(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Edit team</DialogTitle>
        <DialogContent sx={{ pt: "0.5rem !important" }}>
          <TeamForm team={team} onDone={() => setEditing(false)} />
        </DialogContent>
      </Dialog>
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
      <Dialog
        open={creating}
        onClose={() => setCreating(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>New team</DialogTitle>
        <DialogContent sx={{ pt: "0.5rem !important" }}>
          <Typography variant="body2" sx={{ mb: 2 }}>
            A team groups together the groups a collaboration works across,
            giving it a shared home, feed, and visual identity. It does not
            change who can see what.
          </Typography>
          <TeamForm onDone={() => setCreating(false)} />
        </DialogContent>
      </Dialog>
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
