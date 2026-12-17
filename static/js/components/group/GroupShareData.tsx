import { useState } from "react";
import ShareIcon from "@mui/icons-material/Share";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormGroup from "@mui/material/FormGroup";
import Typography from "@mui/material/Typography";
import { showNotification } from "baselayer/components/Notifications";

import { useAppDispatch } from "../../types/hooks";
import { Group } from "../../types";
import {
  type BulkDataShareType,
  useBulkShareGroupDataMutation,
  useGetGroupsQuery,
} from "../../ducks/groups";
import Button from "../Button";
import SearchableSelect from "../SearchableSelect";

const DATA_TYPE_OPTIONS: { key: BulkDataShareType; label: string }[] = [
  { key: "photometry", label: "Photometry" },
  { key: "spectra", label: "Spectra" },
  { key: "photometric_series", label: "Photometric series" },
];

const ALL_DATA_TYPES: BulkDataShareType[] = DATA_TYPE_OPTIONS.map((o) => o.key);

interface GroupShareDataProps {
  groupID: number;
  groupName: string;
}

const GroupShareData = ({ groupID, groupName }: GroupShareDataProps) => {
  const dispatch = useAppDispatch();
  const [open, setOpen] = useState(false);
  const [selectedGroups, setSelectedGroups] = useState<Group[]>([]);
  const [selectedTypes, setSelectedTypes] =
    useState<BulkDataShareType[]>(ALL_DATA_TYPES);
  const [confirmed, setConfirmed] = useState(false);

  const { data: groupsData } = useGetGroupsQuery(undefined, { skip: !open });
  const [bulkShareGroupData, { isLoading }] = useBulkShareGroupDataMutation();

  // `userAccessible` matches API authorization: all non-single-user groups for
  // system admins, and non-single-user member groups for group admins.
  const targetOptions = (groupsData?.userAccessible ?? []).filter(
    (g) => g.id !== groupID && !g["single_user_group"],
  );

  const openDialog = () => {
    setSelectedGroups([]);
    setSelectedTypes(ALL_DATA_TYPES);
    setConfirmed(false);
    setOpen(true);
  };

  const closeDialog = () => {
    if (!isLoading) setOpen(false);
  };

  const toggleType = (key: BulkDataShareType) => {
    setSelectedTypes((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
    );
  };

  const handleSubmit = async () => {
    if (selectedGroups.length === 0 || selectedTypes.length === 0 || !confirmed)
      return;
    const { data, error } = await bulkShareGroupData({
      from_group_id: groupID,
      to_group_ids: selectedGroups.map((g) => g.id),
      data_types: selectedTypes,
      action: "add",
    });
    if (error) return;
    const counts = data?.counts ?? {};
    const summaryParts = DATA_TYPE_OPTIONS.filter((o) =>
      selectedTypes.includes(o.key),
    ).map((o) => `${counts[o.key] ?? 0} ${o.label.toLowerCase()}`);
    const totalShared = Object.values(counts).reduce((a, b) => a + b, 0);
    const groupCountLabel =
      selectedGroups.length === 1
        ? (selectedGroups[0]?.name ?? "1 group")
        : `${selectedGroups.length} groups`;
    dispatch(
      showNotification(
        totalShared > 0
          ? `Shared ${summaryParts.join(", ")} from ${groupName} with ${groupCountLabel}.`
          : `No new data shared — ${groupCountLabel} already has access to the selected data.`,
      ),
    );
    setOpen(false);
  };

  return (
    <>
      <Button
        secondary
        size="small"
        endIcon={<ShareIcon />}
        onClick={openDialog}
        data-testid="shareGroupDataButton"
      >
        Share data
      </Button>
      <Dialog
        fullWidth
        maxWidth="sm"
        open={open}
        onClose={closeDialog}
        aria-label="Share group data"
      >
        <DialogTitle>Share data from {groupName}</DialogTitle>
        <DialogContent dividers>
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <Alert severity="warning" data-testid="shareGroupDataWarning">
              This will share <strong>all</strong> selected data currently
              accessible to <strong>{groupName}</strong> with the target
              group(s) below. Saved sources, comments, and synced copies from
              peer instances are not affected. Group admins cannot undo bulk
              sharing.
            </Alert>

            <SearchableSelect
              multiple
              id="shareGroupDataTargetGroupsSelect"
              label="Share with groups"
              value={selectedGroups}
              onChange={(_event, value) => setSelectedGroups(value as Group[])}
              options={targetOptions}
              getOptionLabel={(group: Group) => group.name}
              isOptionEqualToValue={(option: Group, value: Group) =>
                option.id === value.id
              }
              filterSelectedOptions
              fullWidth
              helperText={
                targetOptions.length === 0
                  ? "No other eligible groups available. You can only share to groups you are a member of."
                  : "Select one or more groups to receive access to this group's data"
              }
              textFieldProps={{
                "data-testid": "shareGroupDataTargetGroupsInput",
              }}
            />

            <Box>
              <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
                Data types to share
              </Typography>
              <FormGroup row>
                {DATA_TYPE_OPTIONS.map(({ key, label }) => (
                  <FormControlLabel
                    key={key}
                    control={
                      <Checkbox
                        checked={selectedTypes.includes(key)}
                        onChange={() => toggleType(key)}
                        data-testid={`shareDataType-${key}`}
                      />
                    }
                    label={label}
                  />
                ))}
              </FormGroup>
            </Box>

            <FormControlLabel
              control={
                <Checkbox
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                  data-testid="confirmShareGroupDataCheckbox"
                />
              }
              label={`I understand this will share all selected data from "${groupName}" with the chosen group(s).`}
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button secondary onClick={closeDialog} disabled={isLoading}>
            Cancel
          </Button>
          <Button
            primary
            onClick={handleSubmit}
            disabled={
              selectedGroups.length === 0 ||
              selectedTypes.length === 0 ||
              !confirmed ||
              isLoading
            }
            data-testid="submitShareGroupDataButton"
          >
            {isLoading ? "Sharing..." : "Share data"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
};

export default GroupShareData;
