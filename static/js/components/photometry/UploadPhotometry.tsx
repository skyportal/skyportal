import { useGetGroupsQuery } from "../../ducks/groups";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";

import { Link, useParams } from "react-router-dom";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import FormControlLabel from "@mui/material/FormControlLabel";
import Switch from "@mui/material/Switch";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import MuiLink from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import { Controller, useForm } from "react-hook-form";
import PapaParse from "papaparse";
import Button from "../Button";
import StyledDataGrid from "../StyledDataGrid";

import NewPhotometryForm from "./NewPhotometry";

import GroupShareSelect from "../group/GroupShareSelect";
import SearchableValueSelect from "../SearchableValueSelect";
import {
  useGetSourceQuery,
  useUploadPhotometryMutation,
} from "../../ducks/source";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetConfigQuery } from "../../ducks/config";
import { useIsReadOnly } from "../../ducks/profile";

const sampleFluxSpaceText = `mjd,flux,fluxerr,zp,magsys,filter,altdata.meta1
58001.,22.,1.,30.,ab,ztfg,44.4
58002.,23.,1.,30.,ab,ztfg,43.1
58003.,22.,1.,30.,ab,ztfg,42.5`;

const sampleMagSpaceText = `mjd,mag,magerr,limiting_mag,magsys,filter,altdata.meta1
58001.,13.3,0.3,18.0,ab,ztfg,44.4
58002.,13.1,0.2,18.0,ab,ztfg,43.1
58003.,12.9,0.3,18.0,ab,ztfg,42.5`;

const sampleRadioText = `mjd,flux,fluxerr,zp,magsys,frequency_ghz,bandwidth_ghz
58001.,310.,12.,23.9,ab,5.5,2
58001.,245.,10.,23.9,ab,9,2
58030.,,9.,23.9,ab,9,2`;

const DATA_TYPES = [
  {
    label: "Flux",
    columns: "mjd, flux, fluxerr, zp, magsys, filter",
    sample: sampleFluxSpaceText,
  },
  {
    label: "Magnitude",
    columns: "mjd, mag, magerr, limiting_mag, magsys, filter",
    sample: sampleMagSpaceText,
  },
  {
    label: "Radio",
    columns: "mjd, flux, fluxerr, zp, magsys, frequency_ghz",
    sample: sampleRadioText,
  },
];

const COLUMN_HELP = [
  ...DATA_TYPES,
  { label: "Optional", columns: "instrument_id, bandwidth_ghz, altdata.*" },
];

const UploadPhotometryForm = () => {
  const dispatch = useAppDispatch();
  const isReadOnly = useIsReadOnly();
  const [uploadPhotometry] = useUploadPhotometryMutation();
  const { data: instrumentList = [] } = useGetInstrumentsQuery() as {
    data: any[];
  };
  const groupsData = useGetGroupsQuery().data?.userAccessible;
  const groups = useMemo(() => groupsData ?? [], [groupsData]);
  const userGroups = useGetGroupsQuery().data?.user ?? [];
  const [showPreview, setShowPreview] = useState(false);
  const [csvData, setCsvData] = useState<any>({});
  const [uploadId, setUploadId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // When set, the uploaded magnitudes are already MW-extinction corrected; the
  // server re-reddens them so storage stays observed (uncorrected).
  const [extinctionCorrected, setExtinctionCorrected] = useState(false);
  const { id } = useParams();
  const { data: source } = useGetSourceQuery(id as string);
  const config = useGetConfigQuery().data as any;
  const {
    handleSubmit,
    reset,
    control,
    getValues,
    setValue,
    clearErrors,

    formState: { errors },
  } = useForm();

  const [selectedGroupIds, setSelectedGroupIds] = useState<number[]>([]);
  // Preselect the source's groups (so uploaded photometry defaults to the same
  // sharing as the source), plus the sitewide public group when the instance
  // defaults uploads to public. Runs once, after the source/groups load, and
  // does not clobber a later manual change.
  const didInitGroups = useRef(false);
  useEffect(() => {
    if (didInitGroups.current || !groups?.length) {
      return;
    }
    const defaultIds = new Set<number>(
      ((source as any)?.groups ?? []).map((g: any) => g.id),
    );
    if (config?.shareDataWithPublicGroupByDefault) {
      const publicGroup = groups.find(
        (g: any) => g.name === config.publicGroupName,
      );
      if (publicGroup) {
        defaultIds.add(publicGroup.id);
      }
    }
    if (defaultIds.size > 0) {
      setSelectedGroupIds([...defaultIds]);
    }
    didInitGroups.current = true;
  }, [source, groups, config]);

  // only show instruments that have an imaging mode
  const sortedInstrumentList = [...instrumentList].filter((instrument: any) =>
    instrument.type.includes("imag"),
  );
  sortedInstrumentList.sort((i1: any, i2: any) => {
    if (i1.name > i2.name) {
      return 1;
    }
    if (i2.name > i1.name) {
      return -1;
    }
    return 0;
  });

  const parseOptions = {
    skipEmptyLines: "greedy",
    delimitersToGuess: [
      ",",
      "\t",
      " ",
      "|",
      ";",
      PapaParse.RECORD_SEP,
      PapaParse.UNIT_SEP,
    ],
  };

  const [inputFormat, setInputFormat] = useState("csv");

  const validateCsvData = () => {
    setShowPreview(false);
    setCsvData({});
    setUploadId(null);
    const currentFormState = getValues();
    if (!currentFormState["csvData"]) {
      return "Missing CSV data";
    }
    const [header, ...dataRows] = PapaParse.parse(
      currentFormState["csvData"].trim(),
      parseOptions,
    ).data as any[];
    const headerLength = header.length;
    if (!(headerLength >= 2)) {
      return "Invalid input: Too few columns";
    }
    if (!(dataRows.length >= 1)) {
      return "Invalid input: There must be a header row and one or more data rows";
    }
    if (!dataRows.every((row) => row.length === headerLength)) {
      return "Invalid input: All data rows must have the same number of columns as header row";
    }
    for (const col of ["mjd", "magsys"]) {
      if (!header.includes(col)) {
        return `Invalid input: Missing required column: ${col}`;
      }
    }
    if (!header.includes("filter") && !header.includes("frequency_ghz")) {
      return "Invalid input: Missing required column: filter or frequency_ghz";
    }
    if (!header.includes("flux") && !header.includes("mag")) {
      return "Invalid input: Missing required column: one of either mag or flux";
    }
    if (header.includes("flux") && !header.includes("zp")) {
      return "Invalid input: missing required column: zp";
    }
    if (header.includes("flux") && !header.includes("fluxerr")) {
      return "Invalid input: missing required column: fluxerr";
    }
    if (header.includes("mag") && !header.includes("limiting_mag")) {
      return "Invalid input: missing required column: limiting_mag";
    }
    if (
      currentFormState["instrumentID"] === "multiple" &&
      !header.includes("instrument_id")
    ) {
      return "Invalid input: missing required column: instrument_id";
    }
    if (
      currentFormState["instrumentID"] !== "multiple" &&
      header.includes("instrument_id")
    ) {
      return "Invalid input: instrument_id already specified in select input";
    }
    return true;
  };

  const handleClickPreview = async (data: any) => {
    const [header, ...dataRows] = PapaParse.parse(
      data.csvData.trim(),
      parseOptions,
    ).data as any[];
    setCsvData({
      columns: header,
      data: dataRows,
    });
    setShowPreview(true);
  };

  const loadCsv = (text: string) => {
    setValue("csvData", text, { shouldDirty: true });
    clearErrors("csvData");
    setShowPreview(false);
    setCsvData({});
    setUploadId(null);
  };

  const handleChooseFile = (event: any) => {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    const reader = new FileReader();
    reader.onload = () => loadCsv(String(reader.result ?? ""));
    reader.onerror = () => {
      dispatch(showNotification(`Could not read ${file.name}`, "error"));
    };
    reader.readAsText(file);
    // Let the same file be chosen again after a reset.
    event.target.value = "";
  };

  const handleReset = () => {
    reset(
      {
        csvData: "",
        instrumentID: "",
        groupIDs: [],
      },
      {
        dirty: false,
      } as any,
    );
    setCsvData({});
    setShowPreview(false);
    setSelectedGroupIds([]);
  };

  const handleClickSubmit = async () => {
    if (isSubmitting || !csvData.columns) {
      return;
    }
    const currentFormState = getValues();
    const data: any = {
      obj_id: id,
      altdata: {},
    };
    if (currentFormState["instrumentID"] !== "multiple") {
      data.instrument_id = currentFormState["instrumentID"];
    }
    csvData.columns.forEach((col: string, idx: number) => {
      const values = csvData.data.map((row: any) => row[idx] || null);
      if (col.startsWith("altdata.")) {
        const altKey = col.split("altdata.")[1] ?? "";
        data.altdata[altKey] = values;
      } else {
        data[col] = values;
      }
    });
    if (selectedGroupIds.length >= 0) {
      data.group_ids = selectedGroupIds;
    }
    if (extinctionCorrected) {
      data.extinction_corrected = true;
    }
    setIsSubmitting(true);
    try {
      const result: any = await uploadPhotometry(data).unwrap();
      handleReset();
      setUploadId(result.upload_id);
    } catch {
      // error notification handled by the baseQuery
    } finally {
      setIsSubmitting(false);
    }
  };

  const groupIDToName: Record<string, string> = {};
  userGroups.forEach((g) => {
    groupIDToName[g.id] = g.name;
  });

  // The user's own single-user group is filtered out of the shareable list, so
  // surface it as "Only me (private)". Selecting it makes group_ids non-empty,
  // which opts the upload out of the sitewide default-share (share only with me).
  const ownGroup = userGroups.find((g) => g["single_user_group"]);
  const groupList = ownGroup
    ? [
        {
          ...ownGroup,
          name: "Only me (private)",
          nickname: "Only me (private)",
        },
        ...groups,
      ]
    : groups;

  if (isReadOnly) {
    return null;
  }

  if (!sortedInstrumentList || !userGroups) {
    return (
      <div>
        <CircularProgress color="secondary" />
      </div>
    );
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Box>
        <MuiLink
          component={Link}
          to={`/source/${id}`}
          color="text.secondary"
          sx={{ display: "inline-flex", alignItems: "center", gap: "4px" }}
        >
          <ArrowBackIcon fontSize="small" /> Back to source
        </MuiLink>
        <Typography variant="h5" sx={{ mt: 1 }}>
          Upload photometry for{" "}
          <Link to={`/source/${id}`} role="link">
            {id}
          </Link>
        </Typography>
        <Tabs
          value={inputFormat}
          onChange={(_event, value) => setInputFormat(value)}
          sx={{ borderBottom: 1, borderColor: "divider" }}
        >
          <Tab value="csv" label="CSV" />
          <Tab value="form" label="Single point" />
        </Tabs>
      </Box>
      {inputFormat === "csv" ? (
        <>
          <Card>
            <CardContent
              component="form"
              onSubmit={handleSubmit(handleClickPreview)}
              sx={{
                display: "grid",
                gridTemplateColumns: {
                  xs: "minmax(0, 1fr)",
                  md: "minmax(0, 3fr) minmax(0, 2fr)",
                },
                columnGap: 4,
                rowGap: 2,
              }}
            >
              <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
                <Box
                  sx={{
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "center",
                    gap: 1,
                  }}
                >
                  <Typography variant="body2" color="text.secondary">
                    Examples
                  </Typography>
                  {DATA_TYPES.map(({ label, sample }) => (
                    <Chip
                      key={label}
                      label={label}
                      size="small"
                      variant="outlined"
                      onClick={() => loadCsv(sample)}
                    />
                  ))}
                  <Button
                    secondary
                    component="label"
                    size="small"
                    sx={{ ml: "auto" }}
                  >
                    Choose file
                    <input
                      type="file"
                      accept=".csv,.tsv,.dat,.txt,text/csv,text/plain"
                      hidden
                      onChange={handleChooseFile}
                    />
                  </Button>
                </Box>
                <Controller
                  name="csvData"
                  control={control}
                  defaultValue=""
                  rules={{ validate: validateCsvData }}
                  render={({ field: { onChange, value } }) => (
                    <TextField
                      name="csvData"
                      multiline
                      fullWidth
                      minRows={14}
                      maxRows={24}
                      placeholder={sampleFluxSpaceText}
                      onChange={(event) => {
                        setShowPreview(false);
                        setCsvData({});
                        setUploadId(null);
                        onChange(event);
                      }}
                      value={value}
                      error={Boolean(errors["csvData"])}
                      helperText={errors["csvData"]?.message as any}
                      slotProps={{
                        htmlInput: {
                          "aria-label": "CSV data",
                          wrap: "off",
                          spellCheck: false,
                          style: { fontFamily: "monospace", fontSize: 13 },
                        },
                      }}
                    />
                  )}
                />
              </Box>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <Controller
                  name="instrumentID"
                  rules={{ required: true }}
                  control={control}
                  defaultValue=""
                  render={({ field: { onChange, value } }) => (
                    <SearchableValueSelect
                      id="instrumentSelectLabel"
                      label="Instrument"
                      error={Boolean(errors["instrumentID"])}
                      helperText={
                        errors["instrumentID"]
                          ? "Select an instrument"
                          : "Hover over an instrument to see its filters"
                      }
                      options={[
                        {
                          id: "multiple",
                          label:
                            "Use instrument_id column (for one or more instruments)",
                        },
                        ...sortedInstrumentList.map((instrument) => ({
                          id: instrument.id,
                          label: `${instrument.name} (ID: ${instrument.id})`,
                          filters: instrument.filters,
                        })),
                      ]}
                      value={value === "" ? null : value}
                      onChange={(newValue) => {
                        setShowPreview(false);
                        setCsvData({});
                        setUploadId(null);
                        onChange(newValue ?? "");
                      }}
                      renderOptionContent={(option) =>
                        option.filters ? (
                          <Tooltip
                            title={`Filters: ${option.filters.join(", ")}`}
                          >
                            <span>{option.label}</span>
                          </Tooltip>
                        ) : (
                          option.label
                        )
                      }
                    />
                  )}
                />
                <GroupShareSelect
                  groupList={groupList}
                  setGroupIDs={setSelectedGroupIds}
                  groupIDs={selectedGroupIds}
                />
                <Tooltip title="Enable if the uploaded magnitudes are already corrected for Milky Way (Galactic) extinction; SkyPortal re-reddens them on upload (SFD dust map + G23 law) so storage stays observed.">
                  <FormControlLabel
                    control={
                      <Switch
                        checked={extinctionCorrected}
                        onChange={(e) =>
                          setExtinctionCorrected(e.target.checked)
                        }
                        size="small"
                        data-testid="extinction-corrected-toggle"
                      />
                    }
                    label="Magnitudes are MW-extinction corrected"
                    sx={{ mx: 0, gap: 1, alignSelf: "flex-start" }}
                  />
                </Tooltip>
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
                      <Typography
                        variant="body2"
                        sx={{ fontFamily: "monospace" }}
                      >
                        {columns}
                      </Typography>
                    </Fragment>
                  ))}
                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{ gridColumn: "1 / -1" }}
                  >
                    Use zp 23.9 for fluxes in µJy. More in the{" "}
                    <a href="https://docs.skyportal.io/api.html#/paths/~1api~1photometry/post">
                      API docs
                    </a>
                    .
                  </Typography>
                </Box>
              </Box>
              <Box
                sx={{
                  gridColumn: "1 / -1",
                  display: "flex",
                  justifyContent: "flex-end",
                  gap: 1,
                }}
              >
                <Button secondary onClick={handleReset}>
                  Clear
                </Button>
                <Button primary type="submit">
                  Preview
                </Button>
              </Box>
            </CardContent>
          </Card>
          {showPreview && csvData.columns && (
            <Card>
              <CardContent
                sx={{ display: "flex", flexDirection: "column", gap: 2 }}
              >
                <Box
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <Typography variant="h6">
                    {csvData.data.length}{" "}
                    {csvData.data.length === 1 ? "point" : "points"}
                  </Typography>
                  <Button
                    primary
                    onClick={handleClickSubmit}
                    disabled={isSubmitting}
                    {...(isSubmitting
                      ? {
                          endIcon: (
                            <CircularProgress size={16} color="inherit" />
                          ),
                        }
                      : {})}
                  >
                    Upload Photometry
                  </Button>
                </Box>
                <StyledDataGrid
                  autoHeight
                  columns={csvData.columns.map((col: any, i: any) => ({
                    field: `col${i}`,
                    headerName: col,
                    flex: 1,
                    minWidth: 100,
                    sortable: false,
                  }))}
                  rows={csvData.data.map((row: any, rowIdx: any) => {
                    const obj = { id: rowIdx };
                    row.forEach((cell: any, i: any) => {
                      (obj as any)[`col${i}`] = cell;
                    });
                    return obj;
                  })}
                  disableColumnFilter
                />
              </CardContent>
            </Card>
          )}
          {uploadId && (
            <Alert severity="success">
              Upload successful. Your upload ID is {uploadId}. To delete these
              data:
              <Box
                component="code"
                sx={{ display: "block", mt: 1, overflowWrap: "anywhere" }}
              >
                {`curl -X DELETE -i -H "Authorization: token <your_token_id>" "${window.location.origin}/api/photometry/bulk_delete/${uploadId}?obj_id=${encodeURIComponent(id ?? "")}"`}
              </Box>
            </Alert>
          )}
        </>
      ) : (
        <Card>
          <CardContent>
            <NewPhotometryForm obj_id={id ?? ""} />
          </CardContent>
        </Card>
      )}
    </Box>
  );
};

export default UploadPhotometryForm;
