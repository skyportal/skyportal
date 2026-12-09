import { useState } from "react";
import Chip from "@mui/material/Chip";
import TextField from "@mui/material/TextField";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import { useUpdateSourceMutation } from "../../ducks/source";
import EditDialog, { emptyChipSx } from "./EditDialog";

interface SourceTNSAssociationProps {
  sourceId: string;
  name?: string | null;
  readOnly?: boolean;
}

const tnsUrl = (name: string) =>
  `https://www.wis-tns.org/object/${name.trim().split(/\s+/).pop()}`;

const SourceTNSAssociation = ({
  sourceId,
  name,
  readOnly = false,
}: SourceTNSAssociationProps) => {
  const dispatch = useAppDispatch();
  const [updateSource] = useUpdateSourceMutation();
  const [open, setOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const trimmed = newName.trim().replace(/\s+/g, " ");

  const submit = async (value: string | null) => {
    setIsSubmitting(true);
    const result = await updateSource({
      id: sourceId,
      payload: { tns_name: value, tns_info: null },
    });
    setIsSubmitting(false);
    if ("error" in result) return;
    dispatch(showNotification("Source TNS name successfully updated."));
    setOpen(false);
  };

  const link = name
    ? {
        component: "a" as const,
        href: tnsUrl(name),
        target: "_blank",
        rel: "noopener noreferrer",
        clickable: true,
      }
    : {};

  return (
    <>
      <Chip
        size="small"
        data-testid="tnsNameChip"
        variant={name ? "filled" : "outlined"}
        sx={name ? undefined : emptyChipSx}
        label={name || "None"}
        {...(readOnly
          ? link
          : {
              onClick: () => {
                setNewName(name ?? "");
                setOpen(true);
              },
            })}
      />
      <EditDialog
        open={open}
        onClose={() => setOpen(false)}
        title="TNS name"
        leftAction={
          name && (
            <Button
              secondary
              onClick={() => submit(null)}
              disabled={isSubmitting}
              data-testid="clearTNSNameButton"
            >
              Clear
            </Button>
          )
        }
        actions={
          <Button
            primary
            onClick={() => submit(trimmed)}
            disabled={isSubmitting || !trimmed || trimmed === name}
            data-testid="updateTNSNameSubmitButton"
          >
            Save
          </Button>
        }
      >
        <TextField
          data-testid="updateTNSNameTextfield"
          size="small"
          label="TNS name"
          placeholder="SN 2024ykl"
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          autoFocus
          fullWidth
        />
        {name && (
          <Button
            size="small"
            sx={{ alignSelf: "flex-start", mt: -1 }}
            href={tnsUrl(name)}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open on TNS
          </Button>
        )}
      </EditDialog>
    </>
  );
};

export default SourceTNSAssociation;
