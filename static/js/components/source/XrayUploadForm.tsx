import { useState } from "react";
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
import softButtonsSx from "../softButtons";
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

interface XrayUploadFormProps {
  sourceId: string;
  onUploaded: () => void;
  onCancel: () => void;
}

const XrayUploadForm = ({
  sourceId,
  onUploaded,
  onCancel,
}: XrayUploadFormProps) => {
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
  const selectedGroups = groups.filter(({ id }) => groupIds.includes(id));

  const submit = async () => {
    if (!file || !selectedGroups.length || !instrumentValid || isLoading)
      return;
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
          group_ids: selectedGroups.map(({ id }) => id),
        },
      }).unwrap();
      setFile(null);
      onUploaded();
    } catch (error) {
      setUploadError(
        error instanceof Error
          ? error.message
          : "Could not upload X-ray photometry.",
      );
    }
  };

  return (
    <Stack
      component="form"
      spacing={2}
      sx={softButtonsSx}
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <Typography variant="body2" color="text.secondary">
        Upload one quantity per file. Include mjd, energy_min and energy_max in
        keV, and either value or upper_limit for each measurement. Optional
        columns are error_minus, error_plus, and obsid. The plot groups
        measurements by energy band and shows the facility label (for example,
        Chandra+NuSTAR for a joint fit) in the hover text.
      </Typography>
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
          label="Uploaded quantity"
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
      <Autocomplete
        multiple
        options={groups}
        value={selectedGroups}
        getOptionLabel={(group) => group.name}
        isOptionEqualToValue={(group, selected) => group.id === selected.id}
        onChange={(_event, selected) =>
          setGroupIds(selected.map(({ id }) => id))
        }
        renderInput={(params) => (
          <TextField {...params} size="small" label="Share with groups" />
        )}
      />
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <Button secondary component="label">
          Choose CSV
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
      {uploadError && <Alert severity="error">{uploadError}</Alert>}
      <Box sx={{ display: "flex", gap: 1 }}>
        <Button
          primary
          type="submit"
          disabled={
            !file || !selectedGroups.length || !instrumentValid || isLoading
          }
        >
          {isLoading ? "Uploading…" : "Upload"}
        </Button>
        <Button secondary onClick={onCancel}>
          Cancel
        </Button>
      </Box>
    </Stack>
  );
};

export default XrayUploadForm;
