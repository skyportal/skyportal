import { useState } from "react";

import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";

import { showNotification } from "baselayer/components/Notifications";

import { useAppDispatch } from "../../types/hooks";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useSaveBrokerObjectAsSourceMutation } from "../../ducks/brokers";
import GroupCheckboxList from "../group/GroupCheckboxList";

interface BrokerSaveButtonProps {
  brokerId: number;
  objectId: string;
}

const BrokerSaveButton = ({ brokerId, objectId }: BrokerSaveButtonProps) => {
  const dispatch = useAppDispatch();
  const { data: groups } = useGetGroupsQuery();
  const [saveObject, { isLoading }] = useSaveBrokerObjectAsSourceMutation();

  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);

  const handleOpen = () => {
    setSelected([]);
    setOpen(true);
  };

  const handleClose = () => {
    setOpen(false);
    setSelected([]);
  };

  const onSave = async () => {
    const res: any = await saveObject({
      brokerId,
      objectId,
      groupIds: selected,
    });
    if (res?.data) {
      dispatch(showNotification(`Saved ${objectId} as a source`));
      handleClose();
    } else {
      const msg = res?.error?.data?.message ?? "Error saving as source";
      dispatch(showNotification(msg, "error"));
    }
  };

  return (
    <>
      <Button size="small" variant="outlined" onClick={handleOpen}>
        Save as source
      </Button>
      <Dialog open={open} onClose={handleClose}>
        <DialogTitle>{`Save ${objectId} to groups`}</DialogTitle>
        <DialogContent>
          <GroupCheckboxList
            groups={groups?.userAccessible ?? []}
            selected={selected}
            onChange={setSelected}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={handleClose}>Cancel</Button>
          <Button
            variant="contained"
            disabled={selected.length === 0 || isLoading}
            onClick={onSave}
          >
            {isLoading ? "Saving…" : "Save"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
};

export default BrokerSaveButton;
