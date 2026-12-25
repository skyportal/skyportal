import { Fragment, useState } from "react";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { v4 as uuid } from "uuid";

import { useGetGroupsQuery } from "../../ducks/groups";
import { useAddAnnotationMutation } from "../../ducks/source";
import Button from "../Button";
import GroupShareSelect from "../group/GroupShareSelect";
import EditDialog from "./EditDialog";
import {
  isXrayInstrument,
  parseXrayCsv,
  XRAY_INSTRUMENT_SUGGESTIONS,
  XRAY_ORIGIN,
  XRAY_QUANTITIES,
  type XrayDataset,
  type XrayQuantity,
} from "./xrayPhotometry";

const quantities = Object.keys(XRAY_QUANTITIES) as XrayQuantity[];

const COLUMN_HELP = [
  { label: "Required", columns: "mjd, energy_min, energy_max" },
  { label: "One of", columns: "value, upper_limit" },
  { label: "Optional", columns: "error_minus, error_plus, obsid" },
];

interface XrayUploadDialogProps {
  sourceId: string;
  onClose: () => void;
}

const XrayUploadDialog = ({ sourceId, onClose }: XrayUploadDialogProps) => {
  const { data: groupData } = useGetGroupsQuery();
  const groups = groupData?.userAccessible ?? [];
  const [upload, { isLoading }] = useAddAnnotationMutation();
  const [instrument, setInstrument] = useState("Chandra ACIS");
  const [quantity, setQuantity] = useState<XrayQuantity>("energy_flux");
  const [groupIds, setGroupIds] = useState<number[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState("");

  const instrumentLabel = instrument.trim();
  const instrumentValid = isXrayInstrument(instrumentLabel);
  const canSubmit =
    file !== null && groupIds.length > 0 && instrumentValid && !isLoading;

  const submit = async () => {
    if (!canSubmit) return;
    setUploadError("");
    try {
      const epochs = parseXrayCsv(await file.text());
      const data: XrayDataset = {
        version: 1,
        quantity,
        instrument: instrumentLabel,
        epochs,
      };
      await upload({
        sourceID: sourceId,
        formData: {
          origin: `${XRAY_ORIGIN}${uuid()}`,
          data,
          group_ids: groupIds,
        },
      }).unwrap();
      onClose();
    } catch (error) {
      setUploadError(
        error instanceof Error
          ? error.message
          : "Could not upload X-ray photometry.",
      );
    }
  };

  return (
    <EditDialog
      open
      onClose={onClose}
      title="Upload X-ray photometry"
      maxWidth="sm"
      actions={
        <Button primary onClick={submit} disabled={!canSubmit}>
          {isLoading ? "Uploading…" : "Upload"}
        </Button>
      }
    >
      <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
        <Autocomplete
          freeSolo
          fullWidth
          options={XRAY_INSTRUMENT_SUGGESTIONS}
          inputValue={instrument}
          onInputChange={(_event, value) => setInstrument(value)}
          renderInput={(params) => (
            <TextField
              {...params}
              size="small"
              label="Facility or instrument"
              error={!instrumentValid}
              helperText={
                instrumentValid
                  ? undefined
                  : "Letters, numbers, spaces and . ( ) + / - only, up to 80 characters"
              }
            />
          )}
        />
        <TextField
          select
          fullWidth
          size="small"
          label="Quantity"
          value={quantity}
          onChange={(event) => setQuantity(event.target.value as XrayQuantity)}
        >
          {quantities.map((key) => (
            <MenuItem key={key} value={key}>
              {XRAY_QUANTITIES[key].label} ({XRAY_QUANTITIES[key].unit})
            </MenuItem>
          ))}
        </TextField>
      </Stack>
      <GroupShareSelect
        groupList={groups}
        groupIDs={groupIds}
        setGroupIDs={setGroupIds}
      />
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <Button secondary component="label">
          Choose file
          <input
            hidden
            type="file"
            accept=".csv,text/csv"
            aria-label="X-ray photometry CSV"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </Button>
        <Typography variant="body2" color="text.secondary" noWrap>
          {file?.name ?? "No file chosen"}
        </Typography>
      </Box>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: "auto minmax(0, 1fr)",
          columnGap: 2,
          rowGap: 1,
          p: 2,
          borderRadius: 1,
          bgcolor: "action.hover",
        }}
      >
        <Typography variant="subtitle2" sx={{ gridColumn: "1 / -1" }}>
          Columns
        </Typography>
        {COLUMN_HELP.map(({ label, columns }) => (
          <Fragment key={label}>
            <Typography variant="body2" color="text.secondary">
              {label}
            </Typography>
            <Typography variant="body2" sx={{ fontFamily: "monospace" }}>
              {columns}
            </Typography>
          </Fragment>
        ))}
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{ gridColumn: "1 / -1" }}
        >
          Energies in keV. One quantity per file.
        </Typography>
      </Box>
      {uploadError && <Alert severity="error">{uploadError}</Alert>}
    </EditDialog>
  );
};

export default XrayUploadDialog;
