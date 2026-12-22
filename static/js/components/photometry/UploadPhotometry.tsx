import { useGetGroupsQuery } from "../../ducks/groups";
import { useEffect, useMemo, useRef, useState } from "react";

import { Link, useParams } from "react-router-dom";
import TextareaAutosize from "@mui/material/TextareaAutosize";
import FormControl from "@mui/material/FormControl";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Box from "@mui/material/Box";
import Tooltip from "@mui/material/Tooltip";
import FormControlLabel from "@mui/material/FormControlLabel";
import Switch from "@mui/material/Switch";
import HelpOutlineIcon from "@mui/icons-material/HelpOutlineOutlined";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import CircularProgress from "@mui/material/CircularProgress";
import Typography from "@mui/material/Typography";
import { makeStyles } from "tss-react/mui";
import { withStyles } from "tss-react/mui";
import { Controller, useForm } from "react-hook-form";
import PapaParse from "papaparse";
import Button from "../Button";
import StyledDataGrid from "../StyledDataGrid";

import NewPhotometryForm from "./NewPhotometry";

import GroupShareSelect from "../group/GroupShareSelect";
import FormValidationError from "../FormValidationError";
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

// `font` is a deprecated HTML element not present in JSX.IntrinsicElements.
const Font: any = "font";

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

export const HtmlTooltip = withStyles(Tooltip, (theme) => ({
  tooltip: {
    backgroundColor: theme.palette.background.paper,
    color: theme.palette.text.primary,
    maxWidth: 700,
    fontSize: theme.typography.pxToRem(12),
    border: "1px solid #dadde9",
  },
}));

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
  const [successMessage, setSuccessMessage] = useState<string | null>("");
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
  const formState = getValues();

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
    setSuccessMessage(null);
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
    setShowPreview(true);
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

  const handleChooseFile = (event: any) => {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      setValue("csvData", String(reader.result ?? ""), { shouldDirty: true });
      clearErrors("csvData");
      setShowPreview(false);
    };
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
  };

  const handleClickSubmit = async () => {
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
    try {
      const result: any = await uploadPhotometry(data).unwrap();
      handleReset();
      const rootURL = `${window.location.protocol}//${window.location.host}`;
      setSuccessMessage(`Upload successful. Your upload ID is ${result.upload_id}
                        To delete these data, use a valid token to make a request of the form:
                        curl -X DELETE -i -H "Authorization: token <your_token_id>" \
                        ${rootURL}/api/photometry/bulk_delete/${result.upload_id}`);
    } catch {
      // error notification handled by the baseQuery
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

  const useStyles = makeStyles()((theme) => ({
    formControl: {
      margin: theme.spacing(1),
      minWidth: 120,
    },
    chips: {
      display: "flex",
      flexWrap: "wrap",
    },
    chip: {
      margin: 2,
    },
    textarea: {
      "::-webkit-input-placeholder": {
        opacity: 0.2,
      },
      "::-moz-placeholder": {
        opacity: 0.2,
      },
      ":-ms-input-placeholder": {
        opacity: 0.2,
      },
    },
  }));
  const { classes } = useStyles();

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
    <div>
      <Link
        to={`/source/${id}`}
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: "4px",
          marginBottom: "0.5rem",
        }}
      >
        <ArrowBackIcon fontSize="small" /> Back to source
      </Link>
      <Typography variant="h5">
        Upload photometry for source&nbsp;
        <Link to={`/source/${id}`} role="link">
          {id}
        </Link>
      </Typography>
      <Box
        sx={{
          m: 1,
        }}
      >
        <Box
          component="span"
          sx={{
            mr: 1,
          }}
        >
          <Button
            variant={inputFormat === "csv" ? "contained" : "outlined"}
            color="primary"
            onClick={() => {
              setInputFormat("csv");
            }}
          >
            Using CSV (bulk)
          </Button>
        </Box>
        <Box
          component="span"
          sx={{
            ml: 1,
          }}
        >
          <Button
            variant={inputFormat === "form" ? "contained" : "outlined"}
            color="primary"
            onClick={() => {
              setInputFormat("form");
            }}
          >
            Using Form (one)
          </Button>
        </Box>
      </Box>
      {inputFormat === "csv" ? (
        <>
          <Card>
            <CardContent>
              <form onSubmit={handleSubmit(handleClickPreview)}>
                <Box
                  sx={{
                    m: 1,
                  }}
                >
                  <Box
                    component="span"
                    sx={{
                      mr: 1,
                    }}
                  >
                    <Button component="label">
                      Choose CSV file
                      <input
                        type="file"
                        accept=".csv,.tsv,.dat,.txt,text/csv,text/plain"
                        hidden
                        onChange={handleChooseFile}
                      />
                    </Button>
                  </Box>
                  <Box
                    component="span"
                    sx={{
                      mr: 1,
                    }}
                  >
                    <Button
                      onClick={() => {
                        setValue("csvData", sampleFluxSpaceText);
                      }}
                    >
                      Load sample flux-space data
                    </Button>
                  </Box>
                  <Box
                    component="span"
                    sx={{
                      ml: 1,
                    }}
                  >
                    <Button
                      onClick={() => {
                        setValue("csvData", sampleMagSpaceText);
                      }}
                    >
                      Load sample mag-space data
                    </Button>
                  </Box>
                  <Box
                    component="span"
                    sx={{
                      ml: 1,
                    }}
                  >
                    <Button
                      onClick={() => {
                        setValue("csvData", sampleRadioText);
                      }}
                    >
                      Load sample radio data
                    </Button>
                  </Box>
                </Box>
                <Box
                  component="span"
                  sx={{
                    m: 1,
                  }}
                >
                  {errors["csvData"] && (
                    <FormValidationError
                      message={errors["csvData"].message as any}
                    />
                  )}
                  <FormControl>
                    <Controller
                      name="csvData"
                      control={control}
                      rules={{ validate: validateCsvData }}
                      render={({ field: { onChange, value } }) => (
                        <TextareaAutosize
                          name="csvData"
                          placeholder={sampleFluxSpaceText}
                          style={{ height: "20em", width: "40em" }}
                          className={classes.textarea}
                          onChange={onChange}
                          value={value}
                        />
                      )}
                    />
                  </FormControl>
                </Box>
                <Box
                  style={{ display: "inline-block" }}
                  sx={{
                    m: 1,
                  }}
                >
                  <Box
                    sx={{
                      display: "flex",
                      alignItems: "center",
                    }}
                  >
                    <Box
                      component="span"
                      sx={{
                        m: 1,
                      }}
                    >
                      <Font size="small">
                        Note: To display an instrument&apos;s available filters,
                        hover over the instrument name in the drop-down menu
                        below.
                        <br />
                      </Font>
                      {/* Always reserve the warning's space so selecting an
                          instrument doesn't shift the form below it. */}
                      <div
                        style={{
                          visibility: errors["instrumentID"]
                            ? "visible"
                            : "hidden",
                        }}
                      >
                        <FormValidationError message="Select an instrument" />
                      </div>
                      <Controller
                        name="instrumentID"
                        rules={{ required: true }}
                        control={control}
                        defaultValue=""
                        render={({ field: { onChange, value } }) => (
                          <SearchableValueSelect
                            id="instrumentSelectLabel"
                            label="Instrument"
                            className={classes.formControl}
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
                            onChange={(newValue) => onChange(newValue ?? "")}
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
                    </Box>
                  </Box>
                  <Box
                    component="span"
                    sx={{
                      m: 1,
                    }}
                  >
                    <GroupShareSelect
                      groupList={groupList}
                      setGroupIDs={setSelectedGroupIds}
                      groupIDs={selectedGroupIds}
                    />
                  </Box>
                  <Box sx={{ mt: 1 }}>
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
                      />
                    </Tooltip>
                  </Box>
                </Box>
                <Box
                  sx={{
                    m: 1,
                  }}
                >
                  <HtmlTooltip
                    title={
                      <>
                        <p>
                          Use this form to upload flux- or mag-space photometry
                          data (only one type per request, not mixed).
                        </p>
                        <p>
                          Required fields (flux-space):&nbsp;
                          <code>
                            mjd,flux,fluxerr,zp,magsys,filter[,instrument_id]
                          </code>
                          <br />
                          Required fields (mag-space):&nbsp;
                          <code>
                            mjd,mag,magerr,limiting_mag,magsys,filter[,instrument_id]
                          </code>
                          <br />
                          See the&nbsp;
                          <a href="https://docs.skyportal.io/api.html#/paths/~1api~1photometry/post">
                            API docs
                          </a>
                          &nbsp;for other allowable fields (note: omit{" "}
                          <code>obj_id</code> here).
                        </p>
                        <p>
                          For radio data, <code>frequency_ghz</code> (central
                          frequency) can replace <code>filter</code>, with an
                          optional <code>bandwidth_ghz</code>. Use{" "}
                          <code>zp=23.9</code> for fluxes in µJy.
                        </p>
                        <p>
                          Other miscellanous metadata can be supplied by
                          preceding the column name with{" "}
                          <code>&quot;altdata.&quot;</code> (e.g.{" "}
                          <code>&quot;altdata.calibrated_to&quot;</code>
                          ). Such fields will ultimately be stored in the
                          photometry table&apos;s <code>altdata</code>
                          &nbsp;JSONB column, e.g.{" "}
                          <code>
                            {"{"}
                            &quot;calibrated_to&quot;: &quot;ps1&quot;, ...
                            {"}"}
                          </code>
                          .
                        </p>
                      </>
                    }
                  >
                    <HelpOutlineIcon />
                  </HtmlTooltip>
                </Box>
                <Box
                  sx={{
                    m: 1,
                  }}
                >
                  <Box
                    component="span"
                    sx={{
                      m: 1,
                    }}
                  >
                    <FormControl>
                      <Button secondary type="submit">
                        Preview in Tabular Form
                      </Button>
                    </FormControl>
                  </Box>
                  <Box
                    component="span"
                    sx={{
                      m: 1,
                    }}
                  >
                    <FormControl>
                      <Button secondary onClick={handleReset}>
                        Clear Form
                      </Button>
                    </FormControl>
                  </Box>
                </Box>
              </form>
            </CardContent>
          </Card>
          {showPreview && csvData.columns && (
            <div>
              <br />
              <br />
              <Card>
                <CardContent>
                  <Box
                    component="span"
                    sx={{
                      m: 1,
                    }}
                  >
                    <Typography variant="h6">Data Preview</Typography>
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
                  </Box>
                </CardContent>
              </Card>
              <br />
              <Box
                component="span"
                sx={{
                  m: 1,
                }}
              >
                <Button secondary onClick={handleClickSubmit}>
                  Upload Photometry
                </Button>
              </Box>
            </div>
          )}
          {successMessage && !formState["dirty"] && (
            <div style={{ whiteSpace: "pre-line" }}>
              <br />
              <Font color="blue">{successMessage}</Font>
            </div>
          )}
        </>
      ) : (
        <Card className={(classes as any).card}>
          <div style={{ padding: "2rem" }}>
            <NewPhotometryForm obj_id={id ?? ""} />
          </div>
        </Card>
      )}
    </div>
  );
};

export default UploadPhotometryForm;
