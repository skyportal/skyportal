import { useState } from "react";
import ClearIcon from "@mui/icons-material/Clear";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";

import { useHasPermission } from "../../ducks/profile";
import { useUpdateSourceMutation } from "../../ducks/source";
import Button from "../Button";

interface SourceTNSAssociationProps {
  sourceId: string;
  name: string;
}

const SourceTNSAssociation = ({
  sourceId,
  name,
}: SourceTNSAssociationProps) => {
  const canRemove = useHasPermission("Upload data");
  const [open, setOpen] = useState(false);
  const [updateSource, { isLoading }] = useUpdateSourceMutation();

  const removeAssociation = async () => {
    const result = await updateSource({
      id: sourceId,
      payload: { tns_name: null, tns_info: null },
    });
    if (!("error" in result)) setOpen(false);
  };

  return (
    <>
      <Chip
        size="small"
        label={name}
        component="a"
        href={`https://www.wis-tns.org/object/${name.trim().split(/\s+/).pop()}`}
        target="_blank"
        rel="noopener noreferrer"
        clickable
      />
      {canRemove && (
        <>
          <Tooltip title="Remove TNS association">
            <IconButton
              aria-label="Remove TNS association"
              size="small"
              sx={{ p: 0, ml: 0.5 }}
              onClick={() => setOpen(true)}
            >
              <ClearIcon sx={{ fontSize: "1rem" }} />
            </IconButton>
          </Tooltip>
          <Dialog
            open={open}
            onClose={isLoading ? undefined : () => setOpen(false)}
          >
            <DialogTitle>Remove TNS association?</DialogTitle>
            <DialogContent>
              This will unlink {name} from {sourceId} in SkyPortal.
            </DialogContent>
            <DialogActions>
              <Button
                autoFocus
                disabled={isLoading}
                onClick={() => setOpen(false)}
              >
                Cancel
              </Button>
              <Button primary disabled={isLoading} onClick={removeAssociation}>
                Remove
              </Button>
            </DialogActions>
          </Dialog>
        </>
      )}
    </>
  );
};

export default SourceTNSAssociation;
