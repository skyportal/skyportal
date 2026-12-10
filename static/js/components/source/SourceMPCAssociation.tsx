import { useEffect, useMemo, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import CloseIcon from "@mui/icons-material/Close";
import EditIcon from "@mui/icons-material/Edit";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Link from "@mui/material/Link";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import { showNotification } from "baselayer/components/Notifications";
import {
  useAddMPCMutation,
  useGetMPCObscodeQuery,
  useUpdateSourceMutation,
} from "../../ducks/source";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import EditDialog, { emptyChipSx, nameLinkSx } from "./EditDialog";

dayjs.extend(utc);

interface SourceMPCAssociationProps {
  sourceId: string;
  name?: string | null;
  firstDetected?: string | null;
  readOnly?: boolean;
}

const mpcUrl = (name: string) =>
  `https://minorplanetcenter.net/db_search/show_object?object_id=${encodeURIComponent(
    name.match(/^\((\w+)\)/)?.[1] ?? name.trim(),
  )}`;

const SourceMPCAssociation = ({
  sourceId,
  name,
  firstDetected,
  readOnly = false,
}: SourceMPCAssociationProps) => {
  const dispatch = useAppDispatch();
  const [updateSource] = useUpdateSourceMutation();
  const [addMPC] = useAddMPCMutation();
  const [open, setOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [nameError, setNameError] = useState("");
  const [editMode, setEditMode] = useState(false);
  const [pending, setPending] = useState<"save" | "search" | "clear" | null>(
    null,
  );
  const { register, control, handleSubmit, setValue, getFieldState } = useForm({
    defaultValues: {
      date: (firstDetected ?? dayjs.utc().format("YYYY-MM-DDTHH:mm")).slice(
        0,
        16,
      ),
      search_radius: 1,
      limiting_magnitude: 24,
      obscode: "",
    },
  });
  const date = useWatch({ control, name: "date" });
  const { data: telescopes = [] } = useGetTelescopesQuery(undefined, {
    skip: !open,
  });
  const { data: defaultObscode } = useGetMPCObscodeQuery(
    { id: sourceId, date },
    { skip: !open || !date },
  );

  useEffect(() => {
    if (defaultObscode && !getFieldState("obscode").isDirty) {
      setValue("obscode", defaultObscode.obscode);
    }
  }, [defaultObscode, getFieldState, setValue]);

  const observatories = useMemo(() => {
    const names: Record<string, string[]> = { 500: ["Geocentric"] };
    telescopes.forEach(({ mpc_obscode, nickname }) => {
      if (mpc_obscode) (names[mpc_obscode] ??= []).push(nickname);
    });
    return names;
  }, [telescopes]);

  const trimmed = newName.trim().replace(/\s+/g, " ");
  const edited = trimmed !== (name ?? "");

  const field = (key: "date" | "search_radius" | "limiting_magnitude") => {
    const { ref, ...rest } = register(key, {
      valueAsNumber: key !== "date",
    });
    return { ...rest, inputRef: ref, size: "small" as const, required: true };
  };

  const save = async () => {
    setPending("save");
    const response = await addMPC({
      id: sourceId,
      formData: { mpc_name: trimmed },
    });
    setPending(null);
    if ("error" in response) {
      setNameError(
        (response.error as any)?.data?.message ?? "MPC check failed",
      );
      return;
    }
    const { mpc_name, warning } = response.data;
    dispatch(
      warning
        ? showNotification(
            `${mpc_name} saved without an MPC check (${warning})`,
            "warning",
          )
        : showNotification(`Linked to ${mpc_name}`),
    );
    setOpen(false);
  };

  const search = async (formData: Record<string, any>) => {
    setPending("search");
    const response = await addMPC({ id: sourceId, formData });
    setPending(null);
    if ("error" in response) return;
    dispatch(
      showNotification(
        `MPC query sent from observatory ${response.data?.obscode}. The MPC name will appear once the MPC answers.`,
      ),
    );
    setOpen(false);
  };

  const clear = async () => {
    setPending("clear");
    const response = await updateSource({
      id: sourceId,
      payload: { mpc_name: null },
    });
    setPending(null);
    if ("error" in response) return;
    dispatch(showNotification("Source MPC name successfully cleared."));
    setOpen(false);
  };

  if (readOnly) {
    return (
      <Chip
        size="small"
        data-testid="mpcNameChip"
        variant={name ? "filled" : "outlined"}
        sx={name ? undefined : emptyChipSx}
        label={name || "None"}
        {...(name
          ? {
              component: "a",
              href: mpcUrl(name),
              target: "_blank",
              rel: "noopener noreferrer",
              clickable: true,
            }
          : {})}
      />
    );
  }

  return (
    <>
      <Chip
        size="small"
        data-testid="mpcNameChip"
        variant={name ? "filled" : "outlined"}
        sx={name ? undefined : emptyChipSx}
        label={name || "None"}
        onClick={() => {
          setNewName(name ?? "");
          setNameError("");
          setEditMode(false);
          setOpen(true);
        }}
      />
      <EditDialog
        open={open}
        onClose={() => setOpen(false)}
        title="MPC"
        closeLabel="Close"
        actions={
          name && (
            <Button
              primary
              onClick={handleSubmit(search)}
              disabled={pending !== null}
              data-testid="mpcSearchButton"
            >
              Search MPC
            </Button>
          )
        }
      >
        {editMode ? (
          <Box sx={{ display: "flex", alignItems: "flex-start", gap: 1.5 }}>
            <TextField
              variant="standard"
              data-testid="updateMPCNameTextfield"
              placeholder="2010 RR154"
              error={!!nameError}
              helperText={
                nameError ||
                (trimmed
                  ? "Checked on the MPC before it is saved"
                  : "Save to remove the MPC name")
              }
              value={newName}
              onChange={(e) => {
                setNewName(e.target.value);
                setNameError("");
              }}
              autoFocus
              fullWidth
              slotProps={{
                input: {
                  sx: { fontSize: "1.25rem", fontWeight: 600 },
                  endAdornment: newName && (
                    <InputAdornment position="end">
                      <IconButton
                        size="small"
                        aria-label="Clear the name"
                        onClick={() => {
                          setNewName("");
                          setNameError("");
                        }}
                        data-testid="clearMPCNameButton"
                        sx={{ color: "text.secondary" }}
                      >
                        <CloseIcon sx={{ fontSize: "1rem" }} />
                      </IconButton>
                    </InputAdornment>
                  ),
                },
                htmlInput: { "aria-label": "MPC name" },
              }}
            />
            <Button
              primary
              size="small"
              sx={{ mt: 0.75, flexShrink: 0 }}
              onClick={trimmed ? save : clear}
              disabled={pending !== null || (!trimmed && !name) || !edited}
              data-testid="updateMPCNameSubmitButton"
            >
              {pending === "save" ? "Checking MPC" : "Save"}
            </Button>
            <Button
              secondary
              size="small"
              sx={{ mt: 0.75, flexShrink: 0 }}
              onClick={() => {
                setEditMode(false);
                setNewName(name ?? "");
                setNameError("");
              }}
              disabled={pending !== null}
              data-testid="cancelMPCEditButton"
            >
              Cancel
            </Button>
          </Box>
        ) : !name ? (
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
            <Button
              primary
              onClick={handleSubmit(search)}
              disabled={pending !== null}
              data-testid="mpcSearchButton"
            >
              Search MPC
            </Button>
            <Link
              component="button"
              variant="body2"
              underline="none"
              onClick={() => setEditMode(true)}
              data-testid="enterMPCNameButton"
              sx={{
                ml: "auto",
                color: "text.secondary",
                "&:hover": { color: "primary.main" },
              }}
            >
              Enter name
            </Link>
          </Box>
        ) : (
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
            <Link
              href={mpcUrl(name ?? "")}
              target="_blank"
              rel="noopener noreferrer"
              underline="none"
              data-testid="mpcLink"
              sx={nameLinkSx}
            >
              {name}
            </Link>
            <Tooltip title="Edit">
              <IconButton
                size="small"
                onClick={() => setEditMode(true)}
                data-testid="editMPCNameButton"
                sx={{
                  color: "text.secondary",
                  "&:hover": { color: "primary.main" },
                }}
              >
                <EditIcon sx={{ fontSize: "1rem" }} />
              </IconButton>
            </Tooltip>
          </Box>
        )}
        <Box sx={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 2 }}>
          <TextField
            {...field("date")}
            type="datetime-local"
            label="Date (UTC)"
            slotProps={{ inputLabel: { shrink: true } }}
            sx={{ gridColumn: "1 / -1" }}
          />
          <TextField
            {...field("search_radius")}
            type="number"
            label="Search radius [arcmin]"
            slotProps={{ htmlInput: { step: 0.1, min: 0 } }}
          />
          <TextField
            {...field("limiting_magnitude")}
            type="number"
            label="Limiting magnitude"
            slotProps={{ htmlInput: { step: 0.1 } }}
          />
          <Controller
            name="obscode"
            control={control}
            render={({ field: { value, onChange } }) => (
              <Autocomplete
                freeSolo
                options={Object.keys(observatories)}
                filterOptions={(codes, { inputValue }) =>
                  codes.includes(inputValue)
                    ? codes
                    : codes.filter((code) =>
                        `${code} ${observatories[code]?.join(" ")}`
                          .toUpperCase()
                          .includes(inputValue),
                      )
                }
                inputValue={value}
                onInputChange={(_event, code) => onChange(code.toUpperCase())}
                renderOption={({ key, ...props }, code) => (
                  <Box component="li" key={key} {...props} sx={{ gap: 1 }}>
                    <b>{code}</b>
                    {observatories[code]?.join(", ")}
                  </Box>
                )}
                renderInput={(params) => (
                  <TextField
                    {...params}
                    size="small"
                    label="Observatory code"
                    slotProps={{
                      ...params.slotProps,
                      inputLabel: {
                        ...params.slotProps.inputLabel,
                        shrink: true,
                      },
                    }}
                    helperText={
                      value === defaultObscode?.obscode
                        ? "Telescope of the closest detection"
                        : " "
                    }
                  />
                )}
                sx={{ gridColumn: "1 / -1" }}
              />
            )}
          />
        </Box>
      </EditDialog>
    </>
  );
};

export default SourceMPCAssociation;
