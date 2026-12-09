import { useState } from "react";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import { alpha } from "@mui/material/styles";
import AddIcon from "@mui/icons-material/Add";
import CheckIcon from "@mui/icons-material/Check";
import DeleteIcon from "@mui/icons-material/Delete";
import EditIcon from "@mui/icons-material/Edit";
import StarIcon from "@mui/icons-material/Star";
import StarBorderIcon from "@mui/icons-material/StarBorder";
import { GridColDef } from "@mui/x-data-grid";

import Button from "../Button";
import ExpandableCell from "../ExpandableCell";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import { useGetFiltersQuery } from "../../ducks/filter";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
  useIsReadOnly,
} from "../../ducks/profile";
import CandidatesPreferencesForm from "./CandidatesPreferencesForm";
import { savedStatusSelectOptions, scanViewOptions } from "./scanFormFields";

const ScanningProfilesToolbar = ({
  onAdd,
  onClose,
}: {
  onAdd?: () => void;
  onClose: () => void;
}) => (
  <DataGridToolbar
    title="Scanning Profiles"
    showExport={false}
    showColumns={false}
    showQuickFilter={false}
    onClose={onClose}
    closeTestId="closeScanningProfilesButton"
  >
    {onAdd && (
      <Tooltip title="New scanning profile">
        <IconButton name="new_scanning_profile" onClick={onAdd}>
          <AddIcon />
        </IconButton>
      </Tooltip>
    )}
  </DataGridToolbar>
);

const chips = (labels: (string | undefined)[]) => (
  <ExpandableCell
    items={labels.map((label, index) => (
      <Chip key={index} size="small" label={label} />
    ))}
  />
);

const unset = (text: string) => (
  <Box component="span" sx={{ color: "text.secondary" }}>
    {text}
  </Box>
);

const redshiftRange = ({ redshiftMinimum: min, redshiftMaximum: max }: any) =>
  min && max
    ? `${min} to ${max}`
    : min
      ? `≥ ${min}`
      : max
        ? `≤ ${max}`
        : unset("Any");

interface ScanningProfilesListProps {
  selectedScanningProfile?: any;
  setSelectedScanningProfile: (...a: any[]) => void;
  onClose: () => void;
}

const ScanningProfilesList = ({
  selectedScanningProfile,
  setSelectedScanningProfile,
  onClose,
}: ScanningProfilesListProps) => {
  const isReadOnly = useIsReadOnly();
  const profiles: any[] =
    (useGetProfileQuery().data?.preferences as any)?.scanningProfiles ?? [];
  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const { data: filters = [] } = useGetFiltersQuery();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();

  const [formOpen, setFormOpen] = useState(false);
  const [editingProfile, setEditingProfile] = useState<any>(null);

  const openForm = (profile: any) => {
    setEditingProfile(profile);
    setFormOpen(true);
  };
  const closeForm = () => setFormOpen(false);
  const updateProfiles = (scanningProfiles: any[]) =>
    updateUserPreferences({ scanningProfiles });
  const isInUse = (row: any) => selectedScanningProfile?.name === row.name;
  const deleteProfile = (row: any) => {
    updateProfiles(profiles.filter((_profile, i) => i !== row.id));
    if (isInUse(row)) setSelectedScanningProfile(null);
  };

  const columns: GridColDef[] = [
    {
      field: "default",
      headerName: "Default",
      description: "Loaded automatically when you open the candidates page",
      width: 80,
      renderCell: ({ row }) => (
        <Tooltip
          title={
            row.default
              ? "Default profile, click to unset"
              : "Make this the default profile"
          }
        >
          <IconButton
            size="small"
            color={row.default ? "warning" : "default"}
            onClick={() =>
              updateProfiles(
                profiles.map((profile, index) => ({
                  ...profile,
                  default: !row.default && index === row.id,
                })),
              )
            }
          >
            {row.default ? <StarIcon /> : <StarBorderIcon />}
          </IconButton>
        </Tooltip>
      ),
    },
    {
      field: "name",
      headerName: "Name",
      flex: 1,
      minWidth: 140,
      renderCell: ({ row }) => (
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 1,
          }}
        >
          {row.name}
          {isInUse(row) && (
            <Tooltip title="Its settings are applied to the current search">
              <Chip
                size="small"
                color="primary"
                icon={<CheckIcon />}
                label="In use"
              />
            </Tooltip>
          )}
        </Box>
      ),
    },
    {
      field: "timeRange",
      headerName: "Time range",
      description: "Searches candidates from this many hours ago until now",
      width: 100,
      renderCell: ({ value }) => (value ? `${value}h` : ""),
    },
    {
      field: "scanView",
      headerName: "Opens on",
      description: "View shown when the profile is loaded",
      width: 130,
      renderCell: ({ value }) =>
        scanViewOptions.find((option) => option.value === (value ?? "objects"))
          ?.label,
    },
    {
      field: "groupIDs",
      headerName: "Groups",
      description: "Groups whose candidates are searched",
      flex: 1.5,
      minWidth: 150,
      renderCell: ({ value }) =>
        chips(value.map((id: number) => groups.find((g) => g.id === id)?.name)),
    },
    {
      field: "filterIDs",
      headerName: "Filters",
      description: "Only candidates that passed these filters",
      flex: 1,
      minWidth: 120,
      renderCell: ({ value }) =>
        value?.length
          ? chips(
              value.map(
                (id: number) => filters.find((f: any) => f.id === id)?.name,
              ),
            )
          : unset("All"),
    },
    {
      field: "savedStatus",
      headerName: "Saved status",
      description: "Whether candidates already saved as sources are included",
      flex: 1.5,
      minWidth: 160,
      renderCell: ({ value, row }) => {
        const label =
          savedStatusSelectOptions.find((option) => option.value === value)
            ?.label ?? "";
        const savedGroups = (row.savedGroupIDs ?? [])
          .map((id: number) => groups.find((g) => g.id === id)?.name)
          .filter(Boolean);
        return savedGroups.length
          ? `${label} (${savedGroups.join(", ")})`
          : label;
      },
    },
    {
      field: "rejectedStatus",
      headerName: "Rejected",
      description: "Whether candidates you rejected are shown",
      width: 90,
      renderCell: ({ value }) => (value === "hide" ? "hidden" : "shown"),
    },
    {
      field: "redshift",
      headerName: "Redshift",
      width: 110,
      renderCell: ({ row }) => redshiftRange(row),
    },
    {
      field: "classifications",
      headerName: "Classifications",
      description: "Only candidates with, or without, these classifications",
      flex: 1,
      minWidth: 150,
      renderCell: ({ row }) =>
        row.classifications?.length ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
            {row.classificationsWith === false ? "Without" : "With"}
            {chips(row.classifications)}
          </Box>
        ) : (
          unset("Any")
        ),
    },
    {
      field: "sortingOrigin",
      headerName: "Sorting",
      description: "Annotation used to order the candidates",
      flex: 1,
      minWidth: 140,
      renderCell: ({ row }) =>
        row.sortingOrigin
          ? `${row.sortingOrigin}: ${row.sortingKey}, ${row.sortingOrder}`
          : unset("Default"),
    },
    {
      field: "manage",
      headerName: "",
      width: 170,
      renderCell: ({ row }) => (
        <Box sx={{ display: "flex", alignItems: "center" }}>
          <Tooltip
            title={
              isInUse(row) ? "" : "Apply this profile's settings to the search"
            }
          >
            <span>
              <Button
                size="small"
                variant="outlined"
                disabled={isInUse(row)}
                onClick={() => {
                  setSelectedScanningProfile(profiles[row.id]);
                  onClose();
                }}
                sx={{ mr: 1 }}
              >
                Load
              </Button>
            </span>
          </Tooltip>
          {!isReadOnly && (
            <>
              <Tooltip title="Edit">
                <IconButton
                  size="small"
                  onClick={() => openForm(profiles[row.id])}
                >
                  <EditIcon />
                </IconButton>
              </Tooltip>
              <Tooltip title="Delete">
                <IconButton
                  size="small"
                  color="error"
                  onClick={() => deleteProfile(row)}
                >
                  <DeleteIcon />
                </IconButton>
              </Tooltip>
            </>
          )}
        </Box>
      ),
    },
  ];

  return (
    <>
      <StyledDataGrid
        autoHeight
        rows={profiles.map((profile, id) => ({ ...profile, id }))}
        columns={columns}
        getRowHeight={() => "auto"}
        getRowClassName={({ row }: any) => (isInUse(row) ? "in-use" : "")}
        sx={{
          "& .MuiDataGrid-cell": { py: 0.5 },
          "& .in-use": {
            bgcolor: (theme: any) => alpha(theme.palette.primary.main, 0.06),
          },
        }}
        disableColumnFilter
        disableColumnSorting
        slots={{ toolbar: ScanningProfilesToolbar }}
        slotProps={{
          toolbar: {
            onAdd: isReadOnly ? undefined : () => openForm(null),
            onClose,
          },
        }}
        showToolbar
      />
      <Dialog open={formOpen} onClose={closeForm} maxWidth="md" fullWidth>
        <DialogTitle>
          {editingProfile ? "Edit scanning profile" : "New scanning profile"}
        </DialogTitle>
        <DialogContent>
          <CandidatesPreferencesForm
            editingProfile={editingProfile}
            onClose={closeForm}
            selectedScanningProfile={selectedScanningProfile}
            setSelectedScanningProfile={setSelectedScanningProfile}
          />
        </DialogContent>
      </Dialog>
    </>
  );
};

export default ScanningProfilesList;
