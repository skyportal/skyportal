import { FormEvent } from "react";

import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import InputAdornment from "@mui/material/InputAdornment";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";

import SegmentedControl from "../SegmentedControl";
import { dec_to_deg, ra_to_deg } from "../../units";

export type SearchMode = "object" | "designation" | "position";

export interface AlertSearch {
  mode: SearchMode;
  objectId: string;
  designation: string;
  ra: string;
  dec: string;
  radius: string;
  survey: string;
  jdStart?: string;
  jdEnd?: string;
}

export const DEFAULT_SEARCH: AlertSearch = {
  mode: "object",
  objectId: "",
  designation: "",
  ra: "",
  dec: "",
  radius: "5",
  survey: "",
};

const ARGUS_OBJECT_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// Mirrors the backend's survey_from_object_id.
const guessSurvey = (objectId: string) => {
  const id = objectId.trim();
  if (/^ZTF\d{2}[a-z]{7}$/.test(id)) return "ZTF";
  if (/^[ACT]20\d{13}[pm]\d{6}$/.test(id)) return "DECAM";
  if (/^(sso)?\d+$/.test(id)) return "LSST";
  if (ARGUS_OBJECT_ID.test(id)) return "ARGUS";
  if (/^ASKAP-\d+$/.test(id)) return "ASKAP";
  if (/^ROMAN-\d+$/.test(id)) return "ROMAN";
  if (/^JWST-\d+$/.test(id)) return "JWST";
  return undefined;
};

const autoSurvey = (objectId: string, surveys: string[]) => {
  const guessed = guessSurvey(objectId);
  return (
    (guessed && surveys.includes(guessed) ? guessed : undefined) ||
    surveys[0] ||
    "ZTF"
  );
};

export const SSO_SURVEYS = ["ZTF", "LSST"];

export const isTrackId = (value: string) =>
  /^BT[0-9A-Za-z~][0-9A-Za-z]{5}$/.test(value.trim());

export const searchSurvey = (search: AlertSearch, surveys: string[]) => {
  if (search.mode === "designation") {
    const ssoSurveys = surveys.filter((s) => SSO_SURVEYS.includes(s));
    return ssoSurveys.includes(search.survey)
      ? search.survey
      : (ssoSurveys[0] ?? "ZTF");
  }
  if (search.survey) return search.survey;
  return autoSurvey(search.mode === "object" ? search.objectId : "", surveys);
};

const inRange = (value: number, min: number, max: number) =>
  Number.isFinite(value) && value >= min && value <= max;

const fieldErrors = (search: AlertSearch) => ({
  ra: search.ra.trim() !== "" && !inRange(ra_to_deg(search.ra.trim()), 0, 360),
  dec:
    search.dec.trim() !== "" &&
    !inRange(dec_to_deg(search.dec.trim()), -90, 90),
  radius: search.radius.trim() !== "" && !(Number(search.radius) > 0),
  jdStart: !!search.jdStart && !Number.isFinite(Number(search.jdStart)),
  jdEnd:
    !!search.jdEnd &&
    (!Number.isFinite(Number(search.jdEnd)) ||
      (!!search.jdStart && Number(search.jdStart) >= Number(search.jdEnd))),
});

export const isComplete = (search: AlertSearch) => {
  if (search.mode === "object") return search.objectId.trim() !== "";
  if (search.mode === "designation") return search.designation.trim() !== "";
  const errors = fieldErrors(search);
  return (
    [search.ra, search.dec, search.radius].every((v) => v.trim() !== "") &&
    !errors.ra &&
    !errors.dec &&
    !errors.radius &&
    !errors.jdStart &&
    !errors.jdEnd
  );
};

interface BrokerAlertSearchProps {
  value: AlertSearch;
  onChange: (value: AlertSearch) => void;
  onSearch: () => void;
  surveys: string[];
  designationSearch: boolean;
  supportsDateFilter: boolean;
  searching: boolean;
}

const BrokerAlertSearch = ({
  value,
  onChange,
  onSearch,
  surveys,
  designationSearch,
  supportsDateFilter,
  searching,
}: BrokerAlertSearchProps) => {
  const set = (patch: Partial<AlertSearch>) => onChange({ ...value, ...patch });
  const errors = fieldErrors(value);
  const shrink = { inputLabel: { shrink: true } };
  const modes = [
    { value: "object" as const, label: "Object" },
    ...(designationSearch
      ? [{ value: "designation" as const, label: "Solar system" }]
      : []),
    { value: "position" as const, label: "Cone search" },
  ];

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (isComplete(value) && !searching) onSearch();
  };

  const designation = value.mode === "designation";
  const surveyOptions = designation
    ? surveys.filter((s) => SSO_SURVEYS.includes(s))
    : surveys;
  const surveyField = surveyOptions.length > 1 && (
    <TextField
      select
      size="small"
      label="Survey"
      value={designation ? searchSurvey(value, surveys) : value.survey}
      onChange={(e) => set({ survey: e.target.value })}
      slotProps={{
        select: {
          displayEmpty: true,
          renderValue: (selected: unknown) =>
            (selected as string) ||
            (value.mode !== "object"
              ? autoSurvey("", surveys)
              : value.objectId.trim()
                ? `Auto (${autoSurvey(value.objectId, surveys)})`
                : "Auto"),
        },
        ...shrink,
      }}
      sx={{ width: 150, flexShrink: 0 }}
    >
      {value.mode === "object" && <MenuItem value="">Auto</MenuItem>}
      {surveyOptions.map((s) => (
        <MenuItem key={s} value={s}>
          {s}
        </MenuItem>
      ))}
    </TextField>
  );

  return (
    <Paper
      variant="outlined"
      component="form"
      onSubmit={submit}
      sx={{ p: 2, mb: 2, display: "flex", flexDirection: "column", gap: 2 }}
    >
      <Box>
        <SegmentedControl
          value={value.mode}
          options={modes}
          onChange={(mode) => set({ mode })}
        />
      </Box>
      <Box
        sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 2 }}
      >
        {value.mode === "object" && (
          <TextField
            size="small"
            label="Object ID"
            value={value.objectId}
            slotProps={shrink}
            onChange={(e) => set({ objectId: e.target.value })}
            autoFocus
            sx={{ flex: "1 1 18rem" }}
          />
        )}
        {designation && (
          <TextField
            size="small"
            label="Designation or track"
            placeholder="e.g. 6993, 10P, BT000575"
            value={value.designation}
            slotProps={shrink}
            onChange={(e) => set({ designation: e.target.value })}
            autoFocus
            sx={{ flex: "1 1 18rem" }}
          />
        )}
        {value.mode === "position" && (
          <>
            <TextField
              size="small"
              label="RA"
              placeholder="deg or HH:MM:SS"
              value={value.ra}
              error={errors.ra}
              slotProps={shrink}
              onChange={(e) => set({ ra: e.target.value })}
              autoFocus
              sx={{ flex: "1 1 10rem" }}
            />
            <TextField
              size="small"
              label="Dec"
              placeholder="deg or ±DD:MM:SS"
              value={value.dec}
              error={errors.dec}
              slotProps={shrink}
              onChange={(e) => set({ dec: e.target.value })}
              sx={{ flex: "1 1 10rem" }}
            />
            <TextField
              size="small"
              label="Radius"
              value={value.radius}
              error={errors.radius}
              onChange={(e) => set({ radius: e.target.value })}
              slotProps={{
                ...shrink,
                input: {
                  endAdornment: (
                    <InputAdornment position="end">arcsec</InputAdornment>
                  ),
                },
              }}
              sx={{ flex: "0 1 9rem" }}
            />
          </>
        )}
        {supportsDateFilter && value.mode === "position" && (
          <>
            <TextField
              type="number"
              size="small"
              label="Start JD"
              value={value.jdStart ?? ""}
              error={errors.jdStart}
              slotProps={{ ...shrink, htmlInput: { step: "any" } }}
              onChange={(e) => set({ jdStart: e.target.value })}
            />
            <TextField
              type="number"
              size="small"
              label="End JD"
              value={value.jdEnd ?? ""}
              error={errors.jdEnd}
              slotProps={{ ...shrink, htmlInput: { step: "any" } }}
              onChange={(e) => set({ jdEnd: e.target.value })}
            />
          </>
        )}
        {(!designation || !isTrackId(value.designation)) && surveyField}
        <Button
          type="submit"
          variant="contained"
          disabled={!isComplete(value) || searching}
          sx={{ flexShrink: 0 }}
        >
          {searching ? "Searching…" : "Search"}
        </Button>
      </Box>
    </Paper>
  );
};

export default BrokerAlertSearch;
