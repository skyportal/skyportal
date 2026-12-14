import { useMemo, useState } from "react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";
import { v4 as uuid } from "uuid";

import { useGetGroupsQuery } from "../../ducks/groups";
import { useAddAnnotationMutation } from "../../ducks/source";
import { BASE_LAYOUT, plotAxisTheme, plotCanvasTheme } from "../../utils";
import Button from "../Button";
import EmptyText from "../EmptyText";
import softButtonsSx from "../softButtons";
import {
  parseXrayCsv,
  readXrayDataset,
  XRAY_INSTRUMENTS,
  XRAY_ORIGIN,
  XRAY_QUANTITIES,
  xrayTraces,
  type XrayDataset,
  type XrayInstrument,
  type XrayQuantity,
} from "./xrayPhotometry";

const Plot = createPlotlyComponent(Plotly);
const quantities = Object.keys(XRAY_QUANTITIES) as XrayQuantity[];

type Props = {
  sourceId: string;
  annotations: { obj_id?: string; origin?: unknown; data?: unknown }[];
  canUpload: boolean;
};

const XrayPhotometryPanel = ({ sourceId, annotations, canUpload }: Props) => {
  const theme = useTheme();
  const { data: groupData } = useGetGroupsQuery(undefined, {
    skip: !canUpload,
  });
  const groups = groupData?.userAccessible ?? [];
  const [upload, { isLoading }] = useAddAnnotationMutation();
  const [instrument, setInstrument] = useState<XrayInstrument>("Chandra ACIS");
  const [quantity, setQuantity] = useState<XrayQuantity>("energy_flux");
  const [selectedQuantity, setSelectedQuantity] =
    useState<XrayQuantity>("energy_flux");
  const [groupIds, setGroupIds] = useState<number[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState("");
  const [saved, setSaved] = useState(false);
  const [showUpload, setShowUpload] = useState(false);

  const datasets = useMemo(
    () =>
      annotations.flatMap(({ obj_id, origin, data }) =>
        obj_id === sourceId ? (readXrayDataset(origin, data) ?? []) : [],
      ),
    [annotations, sourceId],
  );
  const available = quantities.filter((key) =>
    datasets.some((dataset) => dataset.quantity === key),
  );
  const displayed = available.includes(selectedQuantity)
    ? selectedQuantity
    : available[0];
  const traces = displayed ? xrayTraces(datasets, displayed) : [];
  const references = [
    ...new Set(
      datasets.flatMap((dataset) =>
        dataset.quantity === displayed && dataset.reference
          ? [dataset.reference]
          : [],
      ),
    ),
  ];

  if (!canUpload && !datasets.length) return null;

  const selectedGroups = groups.filter(({ id }) => groupIds.includes(id));
  const submit = async () => {
    if (!file || !selectedGroups.length || isLoading) return;
    setUploadError("");
    setSaved(false);
    try {
      const epochs = parseXrayCsv(await file.text());
      const data: XrayDataset = { version: 1, quantity, instrument, epochs };
      await upload({
        sourceID: sourceId,
        formData: {
          origin: `${XRAY_ORIGIN}${uuid()}`,
          data,
          group_ids: selectedGroups.map(({ id }) => id),
        },
      }).unwrap();
      setSelectedQuantity(quantity);
      setFile(null);
      setSaved(true);
      setShowUpload(false);
    } catch (error) {
      setUploadError(
        error instanceof Error
          ? error.message
          : "Could not upload X-ray photometry.",
      );
    }
  };

  return (
    <Accordion disableGutters defaultExpanded={datasets.length > 0}>
      <AccordionSummary
        expandIcon={<ExpandMoreIcon />}
        aria-controls="xray-photometry-content"
        id="xray-photometry-header"
      >
        <Typography sx={{ fontSize: "1.25rem" }}>X-ray Photometry</Typography>
      </AccordionSummary>
      <AccordionDetails>
        <Stack spacing={2} sx={softButtonsSx}>
          {displayed ? (
            <>
              {available.length > 1 ? (
                <TextField
                  select
                  label="Quantity"
                  size="small"
                  value={displayed}
                  onChange={(event) =>
                    setSelectedQuantity(event.target.value as XrayQuantity)
                  }
                  sx={{ alignSelf: "flex-start", minWidth: "14rem" }}
                >
                  {available.map((key) => (
                    <MenuItem key={key} value={key}>
                      {XRAY_QUANTITIES[key].label}
                    </MenuItem>
                  ))}
                </TextField>
              ) : (
                <Typography variant="body2">
                  {XRAY_QUANTITIES[displayed].label}
                </Typography>
              )}
              <Plot
                data={traces}
                layout={{
                  ...plotCanvasTheme(theme),
                  autosize: true,
                  margin: { t: 8, r: 12, b: 48, l: 64 },
                  xaxis: {
                    ...BASE_LAYOUT,
                    ...plotAxisTheme(theme),
                    title: { text: "MJD" },
                    tickformat: ".6~f",
                  },
                  yaxis: {
                    ...BASE_LAYOUT,
                    ...plotAxisTheme(theme),
                    title: {
                      text: XRAY_QUANTITIES[displayed].unit,
                    },
                    exponentformat: "e",
                  },
                  legend: {
                    orientation: "h",
                    y: -0.22,
                    entrywidthmode: "fraction",
                    entrywidth: 1,
                  },
                }}
                config={{
                  responsive: true,
                  displaylogo: false,
                  toImageButtonOptions: {
                    filename: `${sourceId}-xray-photometry`,
                    width: null,
                    height: null,
                  },
                }}
                style={{
                  width: "100%",
                  height: traces.length > 4 ? "30rem" : "23rem",
                }}
                useResizeHandler
              />
              {references.map((reference) => (
                <Link
                  key={reference}
                  href={reference}
                  target="_blank"
                  rel="noreferrer"
                  variant="caption"
                >
                  DOI {reference.replace("https://doi.org/", "")}
                </Link>
              ))}
            </>
          ) : (
            <EmptyText>No X-ray photometry yet.</EmptyText>
          )}
          {saved && (
            <Alert severity="success">X-ray photometry uploaded.</Alert>
          )}
          {canUpload && !showUpload && (
            <Button
              secondary
              onClick={() => setShowUpload(true)}
              sx={{ alignSelf: "flex-start" }}
            >
              Upload X-ray photometry
            </Button>
          )}
          {canUpload && showUpload && (
            <Stack
              component="form"
              spacing={2}
              onSubmit={(event) => {
                event.preventDefault();
                void submit();
              }}
            >
              <Typography variant="body2" color="text.secondary">
                Upload one quantity per file. Include mjd, energy_min and
                energy_max in keV, and either value or upper_limit for each
                measurement. Optional columns are error_minus, error_plus, and
                obsid.
              </Typography>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField
                  select
                  fullWidth
                  size="small"
                  label="Instrument"
                  value={instrument}
                  onChange={(event) =>
                    setInstrument(event.target.value as XrayInstrument)
                  }
                >
                  {XRAY_INSTRUMENTS.map((name) => (
                    <MenuItem key={name} value={name}>
                      {name}
                    </MenuItem>
                  ))}
                </TextField>
                <TextField
                  select
                  fullWidth
                  size="small"
                  label="Uploaded quantity"
                  value={quantity}
                  onChange={(event) =>
                    setQuantity(event.target.value as XrayQuantity)
                  }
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
                isOptionEqualToValue={(group, selected) =>
                  group.id === selected.id
                }
                onChange={(_event, selected) =>
                  setGroupIds(selected.map(({ id }) => id))
                }
                renderInput={(params) => (
                  <TextField
                    {...params}
                    size="small"
                    label="Share with groups"
                  />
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
                    onChange={(event) =>
                      setFile(event.target.files?.[0] ?? null)
                    }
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
                  disabled={!file || !selectedGroups.length || isLoading}
                >
                  {isLoading ? "Uploading…" : "Upload"}
                </Button>
                <Button secondary onClick={() => setShowUpload(false)}>
                  Cancel
                </Button>
              </Box>
            </Stack>
          )}
        </Stack>
      </AccordionDetails>
    </Accordion>
  );
};

export default XrayPhotometryPanel;
