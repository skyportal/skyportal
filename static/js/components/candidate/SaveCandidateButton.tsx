import { useState } from "react";
import type { MouseEvent } from "react";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import ButtonGroup from "@mui/material/ButtonGroup";
import ArrowDropDownIcon from "@mui/icons-material/ArrowDropDown";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";

import { useSaveSourceMutation } from "../../ducks/source";
import FormValidationError from "../FormValidationError";
import GroupCheckboxList from "../group/GroupCheckboxList";

interface GroupOption {
  id: number;
  name: string;
  nickname?: string | null;
}

interface SaveCandidateButtonProps {
  candidate: {
    id?: string;
    passing_group_ids?: number[];
  };
  userGroups: GroupOption[];
  filterGroups: GroupOption[];
}

const compactSx = {
  minWidth: 0,
  py: 0,
  px: 1.25,
  fontSize: "0.75rem",
  lineHeight: "1.5rem",
};

const SaveCandidateButton = ({
  candidate,
  userGroups,
  filterGroups,
}: SaveCandidateButtonProps) => {
  const dispatch = useAppDispatch();
  const [saveSource, { isLoading }] = useSaveSourceMutation();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [showError, setShowError] = useState(false);

  const openDialog = () => {
    setSelected(filterGroups.map((group) => group.id));
    setShowError(false);
    setDialogOpen(true);
  };

  const save = async (group_ids: number[]) => {
    if (isLoading) return false;
    const { error } = await saveSource({ id: candidate.id, group_ids });
    if (error) return false;
    const names = group_ids.flatMap(
      (id) => userGroups.find((g) => g.id === id)?.name ?? [],
    );
    dispatch(
      showNotification(
        `Candidate successfully saved to group${
          names.length > 1 ? "s" : ""
        }: ${names.join()}.`,
      ),
    );
    return true;
  };

  const onSubmit = async () => {
    if (selected.length === 0) {
      setShowError(true);
    } else if (await save(selected)) {
      setDialogOpen(false);
    }
  };

  const quickSave = filterGroups.length > 0;
  const groupName = (group: GroupOption) => group.nickname || group.name;
  const options = [
    ...(filterGroups.length > 1
      ? filterGroups.map((group) => ({
          label: `Save to ${groupName(group)} only`,
          onClick: () => save([group.id]),
        }))
      : []),
    { label: "Other...", onClick: openDialog },
  ];

  return (
    <>
      <ButtonGroup
        variant={quickSave ? "contained" : "outlined"}
        size="small"
        disableElevation
        disabled={isLoading}
      >
        <Tooltip
          title={
            quickSave
              ? `Save to ${filterGroups.map(groupName).join(", ")}`
              : "Save to other groups"
          }
        >
          <Button
            onClick={() =>
              quickSave ? save(filterGroups.map((g) => g.id)) : openDialog()
            }
            disabled={isLoading}
            name={`initialSaveCandidateButton${candidate.id}`}
            data-testid={`saveCandidateButton_${candidate.id}`}
            sx={compactSx}
          >
            {isLoading ? "Saving…" : "Save"}
          </Button>
        </Tooltip>
        {quickSave && (
          <Button
            aria-haspopup="menu"
            aria-label="More save options"
            disabled={isLoading}
            name={`saveCandidateButtonDropDownArrow${candidate.id}`}
            onClick={(event: MouseEvent<HTMLElement>) =>
              setMenuAnchor(event.currentTarget)
            }
            sx={{ ...compactSx, px: 0 }}
          >
            <ArrowDropDownIcon fontSize="small" />
          </Button>
        )}
      </ButtonGroup>
      <Menu
        anchorEl={menuAnchor}
        open={Boolean(menuAnchor)}
        onClose={() => setMenuAnchor(null)}
      >
        {options.map(({ label, onClick }) => (
          <MenuItem
            key={label}
            dense
            disabled={isLoading}
            {...{ name: `buttonMenuOption${candidate.id}_${label}` }}
            onClick={() => {
              setMenuAnchor(null);
              onClick();
            }}
          >
            {label}
          </MenuItem>
        ))}
      </Menu>

      <Dialog open={dialogOpen} onClose={() => setDialogOpen(false)}>
        <DialogTitle>Select one or more groups:</DialogTitle>
        <DialogContent>
          {showError && (
            <FormValidationError message="Select at least one group." />
          )}
          <GroupCheckboxList
            groups={userGroups}
            selected={selected}
            onChange={setSelected}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
          <Button
            secondary
            disabled={isLoading}
            onClick={onSubmit}
            name={`finalSaveCandidateButton${candidate.id}`}
          >
            {isLoading ? "Saving…" : "Save"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
};

export default SaveCandidateButton;
