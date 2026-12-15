import { useState } from "react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import FormControlLabel from "@mui/material/FormControlLabel";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";
import { v4 as uuid } from "uuid";

import { useGetGroupsQuery } from "../../ducks/groups";
import { useAddAnnotationMutation } from "../../ducks/source";
import { BASE_LAYOUT, plotAxisTheme, plotCanvasTheme } from "../../utils";
import {
  isLogTimeSinceT0,
  usePlotAxes,
  withLogTimeSinceT0,
  type PlotAxesState,
} from "../plot/plotAxes";
import Button from "../Button";
import EmptyText from "../EmptyText";
import softButtonsSx from "../softButtons";
import {
  isXrayInstrument,
  parseXrayCsv,
  XRAY_INSTRUMENT_SUGGESTIONS,
  XRAY_ORIGIN,
  XRAY_QUANTITIES,
  xrayTraces,
  type XrayDataset,
  type XrayQuantity,
} from "./xrayPhotometry";

const Plot = createPlotlyComponent(Plotly);
const quantities = Object.keys(XRAY_QUANTITIES) as XrayQuantity[];
const logAxis = { type: "log", exponentformat: "power", showexponent: "all" };

type Props = {
  sourceId: string;
  datasets: XrayDataset[];
  canUpload: boolean;
  t0?: number | null;
  // Axis switches shared with the photometry plot.
  axes?: PlotAxesState;
};

const XrayPhotometryPanel = ({
  sourceId,
  datasets,
  canUpload,
  t0 = null,
  axes,
}: Props) => {
  const theme = useTheme();
  const { data: groupData } = useGetGroupsQuery(undefined, {
    skip: !canUpload,
  });
  const groups = groupData?.userAccessible ?? [];
  const [upload, { isLoading }] = useAddAnnotationMutation();
  const [instrument, setInstrument] = useState("Chandra ACIS");
  const [quantity, setQuantity] = useState<XrayQuantity>("energy_flux");
  const [selectedQuantity, setSelectedQuantity] =
    useState<XrayQuantity>("energy_flux");
  const [groupIds, setGroupIds] = useState<number[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState("");
  const [saved, setSaved] = useState(false);
  const [showUpload, setShowUpload] = useState(false);
  const [plotAxes, setPlotAxes] = usePlotAxes(axes);
  const { logFlux } = plotAxes;

  const available = quantities.filter((key) =>
    datasets.some((dataset) => dataset.quantity === key),
  );
  const displayed = available.includes(selectedQuantity)
    ? selectedQuantity
    : available[0];
  const hasEpochAfterT0 =
    t0 !== null &&
    datasets.some(
      (dataset) =>
        dataset.quantity === displayed &&
        dataset.epochs.some(({ mjd }) => mjd > t0),
    );
  const sinceT0 = isLogTimeSinceT0(plotAxes) && hasEpochAfterT0;
  const { traces, hidden } = displayed
    ? xrayTraces(datasets, displayed, { t0: sinceT0 ? t0 : null, logFlux })
    : { traces: [], hidden: 0 };
  const hiddenReasons = [
    logFlux && "a log flux axis needs positive values",
    sinceT0 && "a log time axis needs epochs after T0",
  ].filter(Boolean);
  const instrumentLabel = instrument.trim();
  const instrumentValid = isXrayInstrument(instrumentLabel);
  const references = [
    ...new Set(
      datasets.flatMap((dataset) =>
        dataset.quantity === displayed && dataset.reference
          ? [dataset.reference]
          : [],
      ),
    ),
  ];

  const selectedGroups = groups.filter(({ id }) => groupIds.includes(id));
  const submit = async () => {
    if (!file || !selectedGroups.length || !instrumentValid || isLoading)
      return;
    setUploadError("");
    setSaved(false);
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
              <Box
                sx={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  columnGap: 2,
                  rowGap: 1,
                }}
              >
                {available.length > 1 ? (
                  <TextField
                    select
                    label="Quantity"
                    size="small"
                    value={displayed}
                    onChange={(event) =>
                      setSelectedQuantity(event.target.value as XrayQuantity)
                    }
                    sx={{ minWidth: "14rem" }}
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
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      checked={logFlux}
                      onChange={() =>
                        setPlotAxes((current) => ({
                          ...current,
                          logFlux: !current.logFlux,
                        }))
                      }
                    />
                  }
                  label="Log flux"
                />
                <Tooltip
                  title={
                    t0 === null
                      ? "Set the source T0 to plot time since T0."
                      : hasEpochAfterT0
                        ? ""
                        : "Every epoch is before T0."
                  }
                >
                  <FormControlLabel
                    control={
                      <Switch
                        size="small"
                        disabled={!hasEpochAfterT0}
                        checked={sinceT0}
                        onChange={() =>
                          setPlotAxes((current) =>
                            withLogTimeSinceT0(
                              current,
                              !isLogTimeSinceT0(current),
                            ),
                          )
                        }
                      />
                    }
                    label="Log time since T0"
                  />
                </Tooltip>
              </Box>
              <Plot
                data={traces}
                layout={{
                  ...plotCanvasTheme(theme),
                  autosize: true,
                  margin: { t: 8, r: 12, b: 48, l: 64 },
                  xaxis: {
                    ...BASE_LAYOUT,
                    ...plotAxisTheme(theme),
                    ...(sinceT0
                      ? { title: { text: "T - T0 (s)" }, ...logAxis }
                      : { title: { text: "MJD" }, tickformat: ".6~f" }),
                  },
                  yaxis: {
                    ...BASE_LAYOUT,
                    ...plotAxisTheme(theme),
                    title: {
                      text: XRAY_QUANTITIES[displayed].unit,
                    },
                    ...(logFlux ? logAxis : { exponentformat: "e" }),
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
              {hidden > 0 && (
                <Typography variant="caption" color="text.secondary">
                  {hidden}{" "}
                  {hidden === 1 ? "measurement is" : "measurements are"} not
                  shown: {hiddenReasons.join(", and ")}.
                </Typography>
              )}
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
                obsid. The plot groups measurements by energy band and shows the
                facility label (for example, Chandra+NuSTAR for a joint fit) in
                the hover text.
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
                  disabled={
                    !file ||
                    !selectedGroups.length ||
                    !instrumentValid ||
                    isLoading
                  }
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
