import { useState } from "react";
import EditIcon from "@mui/icons-material/Edit";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";

import { useHasPermission } from "../../ducks/profile";
import { useUpdateSourceMutation } from "../../ducks/source";
import Button from "../Button";
import EditDialog from "./EditDialog";

interface SourceTNSAssociationProps {
  sourceId: string;
  name?: string | null;
}

const SourceTNSAssociation = ({
  sourceId,
  name,
}: SourceTNSAssociationProps) => {
  const canEdit = useHasPermission("Upload data");
  const [open, setOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [updateSource, { isLoading }] = useUpdateSourceMutation();

  const save = async (tnsName: string | null) => {
    const result = await updateSource({
      id: sourceId,
      payload: { tns_name: tnsName, tns_info: null },
    });
    if (!("error" in result)) setOpen(false);
  };

  const trimmed = newName.trim().replace(/\s+/g, " ");

  return (
    <>
      {name && (
        <Chip
          size="small"
          label={name}
          component="a"
          href={`https://www.wis-tns.org/object/${name.trim().split(/\s+/).pop()}`}
          target="_blank"
          rel="noopener noreferrer"
          clickable
        />
      )}
      {canEdit && (
        <>
          <Tooltip title="Edit TNS name">
            <IconButton
              aria-label="Edit TNS name"
              size="small"
              sx={{ p: 0, ml: 0.5 }}
              onClick={() => {
                setNewName(name ?? "");
                setOpen(true);
              }}
            >
              <EditIcon sx={{ fontSize: "1rem" }} />
            </IconButton>
          </Tooltip>
          <EditDialog
            open={open}
            onClose={() => !isLoading && setOpen(false)}
            title="TNS name"
            leftAction={
              name && (
                <Button
                  disabled={isLoading}
                  onClick={() => save(null)}
                  color="error"
                >
                  Remove
                </Button>
              )
            }
            actions={
              <Button
                primary
                disabled={isLoading || !trimmed || trimmed === name}
                onClick={() => save(trimmed)}
              >
                Save
              </Button>
            }
          >
            <TextField
              size="small"
              label="TNS name"
              placeholder="SN 2024ykl"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              autoFocus
              fullWidth
            />
          </EditDialog>
        </>
      )}
    </>
  );
};

export default SourceTNSAssociation;
