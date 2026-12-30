import { useGetGroupsQuery } from "../../ducks/groups";
import React, { Suspense, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import CollapsibleDataGrid from "../CollapsibleDataGrid";

import Form from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";
import { dataUriToBuffer } from "data-uri-to-buffer";
import MuiLink from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import Grid from "@mui/material/Grid";
import HelpOutlineIcon from "@mui/icons-material/HelpOutlineOutlined";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import CircularProgress from "@mui/material/CircularProgress";
import embedVega from "../plot/vegaEmbed";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import { showNotification } from "baselayer/components/Notifications";

import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import VisibilityIcon from "@mui/icons-material/Visibility";
import Button from "../Button";

import withRouter from "../withRouter";

import { useAppDispatch } from "../../types/hooks";
import {
  useParseASCIISpectrumMutation,
  useUploadASCIISpectrumMutation,
} from "../../ducks/spectra";
import { useGetSourceQuery } from "../../ducks/source";
import { useGetUsersQuery } from "../../ducks/users";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import { compareUsersByLastName, userLabel } from "../../utils/format";
import Paper from "../Paper";
import Spinner from "../Spinner";
import SearchableSelectWidget from "../SearchableSelectWidget";
import {
  spectrumCreditsErrors,
  spectrumCreditsOrder,
  spectrumCreditsPayload,
  spectrumCreditsSchema,
  spectrumCreditsUiSchema,
} from "./spectrumCredits";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetProfileQuery, useIsReadOnly } from "../../ducks/profile";

dayjs.extend(utc);

const parseIntParam = (
  value: string | null,
  fallback: number | undefined,
): number | undefined => {
  if (value == null) return fallback;
  const parsedInt = parseInt(value, 10);
  return Number.isNaN(parsedInt) ? fallback : parsedInt;
};

const parseFloatParam = (value: string | null): number | undefined => {
  if (value == null) return undefined;
  const parsedFloat = parseFloat(value);
  return Number.isNaN(parsedFloat) ? undefined : parsedFloat;
};

const spectrumPreviewSpec = (data: any): any => ({
  $schema: "https://vega.github.io/schema/vega-lite/v6.2.0.json",
  width: "container",
  height: 200,
  data: { values: data },
  mark: "line",
  encoding: {
    x: {
      field: "wavelength",
      type: "quantitative",
      title: "Wavelength (Angstroms)",
    },
    y: { field: "flux", type: "quantitative", axis: { format: ".2e" } },
  },
});

interface SpectrumPreviewProps {
  data: any[];
}

const SpectrumPreview = React.memo(({ data }: SpectrumPreviewProps) => {
  return (
    <Box
      ref={(node: any) => {
        if (node)
          embedVega(node, spectrumPreviewSpec(data), { actions: false });
      }}
      sx={{ width: "100%" }}
    />
  );
});

SpectrumPreview.displayName = "SpectrumPreview";

interface UploadSpectrumFormProps {
  route: { id: string };
}

const UploadSpectrumForm = ({ route }: UploadSpectrumFormProps) => {
  const isReadOnly = useIsReadOnly();
  const dispatch = useAppDispatch();
  const groups = useGetGroupsQuery().data?.all ?? null;
  const [parsed, setParsed] = useState<any>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [parseASCIISpectrum] = useParseASCIISpectrumMutation();
  const [uploadASCIISpectrum] = useUploadASCIISpectrumMutation();
  const { data: usersData } = useGetUsersQuery();
  const users = usersData?.users;
  const { data: profile } = useGetProfileQuery();
  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: telescopes = [] } = useGetTelescopesQuery();
  const { data: source } = useGetSourceQuery(route.id);
  const config = useGetConfigQuery().data as any;
  // Default share: the source's groups, plus the sitewide public group when the
  // instance defaults uploads to public.
  const defaultShareGroupIds = useMemo(() => {
    const ids = new Set<number>(
      ((source as any)?.groups ?? []).map((g: any) => g.id),
    );
    if (config?.shareDataWithPublicGroupByDefault && groups) {
      const publicGroup = groups.find(
        (g: any) => g.name === config.publicGroupName,
      );
      if (publicGroup) {
        ids.add(publicGroup.id);
      }
    }
    return [...ids];
  }, [source, config, groups]);
  // `all` includes every single-user group, so drop them and surface only the
  // user's own as "Only me (private)". Selecting it makes group_ids non-empty,
  // which opts the upload out of the sitewide default-share (share only with me).
  const ownGroup = (useGetGroupsQuery().data?.user ?? []).find(
    (g: any) => g.single_user_group,
  );
  const sharableGroups = (groups ?? []).filter(
    (g: any) => !g.single_user_group,
  );
  const groupOptions = ownGroup
    ? [{ ...ownGroup, name: "Only me (private)" }, ...sharableGroups]
    : sharableGroups;
  const [persistentFormData, setPersistentFormData] = useState<any>({});
  const [formKey, setFormKey] = useState<any>(null);
  const [header, setHeader] = useState<any[]>([]);
  const [data, setData] = useState<any[]>([]);
  const [headerHasComments, setHeaderHasComments] = useState(false);
  const spectrumTypes = (useGetConfigQuery().data as any)?.allowedSpectrumTypes;

  const defaultSpectrumType = (useGetConfigQuery().data as any)
    ?.defaultSpectrumType;
  const [searchParams] = useSearchParams();
  const [uploadedFromURL, setUploadedFromURL] = useState(false);
  const userEnumOptions = useMemo(() => {
    const sortedUsers = [...(users ?? [])].sort(compareUsersByLastName);
    return {
      enum: sortedUsers.map((user: any) => user.id),
      enumNames: sortedUsers.map((user: any) => userLabel(user, true)),
    };
  }, [users]);

  const unwrapQuotes = (str: any) =>
    str && str.startsWith('"') && str.endsWith('"') ? str.slice(1, -1) : str;

  // utility to get a list of integers from a comma-separated URL parameter
  const getIntList = (param: string) =>
    searchParams
      .get(param)
      ?.split(",")
      .map((id) => parseInt(id, 10));

  // on page load or refresh, reset the locally-parsed spectrum
  useEffect(() => {
    if (!source) {
      return;
    }
    (async () => {
      setParsed(null);

      let file: any;
      const fileUrl = unwrapQuotes(searchParams.get("file_url"));
      const fileName = unwrapQuotes(searchParams.get("file_name"));

      if (fileUrl) {
        const response = await fetch(fileUrl);
        const blob = await response.blob();
        const reader = new FileReader();
        // we want to set the file to a data url, so we can pass it to the form
        file = await new Promise((resolve) => {
          reader.onloadend = () => resolve(reader.result);
          reader.readAsDataURL(blob);
        });
        if (!file.includes("name=")) {
          const type = file.split(";")[0].split(":")[1];
          file = file.replace(type, `${type};name=${fileName}`);
        }
        setUploadedFromURL(true);
      }

      setPersistentFormData({
        file,
        group_ids: getIntList("group_ids") ?? defaultShareGroupIds,
        mjd: parseFloatParam(searchParams.get("mjd")),
        wave_column: parseIntParam(searchParams.get("wave_column"), 0),
        flux_column: parseIntParam(searchParams.get("flux_column"), 1),
        fluxerr_column: parseIntParam(
          searchParams.get("fluxerr_column"),
          undefined,
        ),
        has_fluxerr: searchParams.get("has_fluxerr") || "No",
        instrument_id: parseIntParam(
          searchParams.get("instrument_id"),
          undefined,
        ),
        spectrum_type:
          searchParams.get("spectrum_type") || defaultSpectrumType || "source",
        user_label: searchParams.get("user_label") || undefined,
        observed_by: getIntList("observed_by"),
        reduced_by: getIntList("reduced_by"),
      });
    })();
  }, [
    source,
    route.id,
    searchParams,
    defaultShareGroupIds,
    defaultSpectrumType,
  ]);

  useEffect(() => {
    if (!parsed) return;

    const newData: any[] = [];
    let hasComments = false;
    const newHeader: any[] = parsed.altdata
      ? Object.entries(parsed.altdata).map(([key, value]: [string, any]) => {
          if (value && typeof value === "object") {
            hasComments = true;
            return { key, value: value.value, comment: value.comment };
          }
          return { key, value };
        })
      : [];

    if (hasComments) {
      // Set default comment to null if not present
      newHeader.forEach((obj: any) => (obj.comment ??= null)); // Assign only if the left side is null or undefined
    }
    parsed.wavelengths.forEach((w: any, i: number) => {
      const datum = {
        flux: parsed.fluxes[i],
        wavelength: w,
        ...(parsed.errors?.[i] != null && { error: parsed.errors[i] }),
      };
      newData.push(datum);
    });
    setHeaderHasComments(hasComments);
    setHeader(newHeader);
    setData(newData);
  }, [parsed]);

  if (isReadOnly) {
    return null;
  }

  if (
    !groups ||
    !instrumentList ||
    !telescopes ||
    !users?.length ||
    source?.id !== route.id
  ) {
    return <Spinner />;
  }

  const instruments = instrumentList.filter((i: any) =>
    i.type.includes("spec"),
  );
  const roboticObserver =
    instruments.find((i: any) => i.id === persistentFormData?.instrument_id)
      ?.default_observer || "Robotic";
  const credits = spectrumCreditsSchema(
    userEnumOptions.enum,
    persistentFormData,
    roboticObserver,
  );

  const header_columns: any[] = [
    { field: "key", headerName: "Key", flex: 1, minWidth: 120 },
    { field: "value", headerName: "Value", flex: 1, minWidth: 120 },
    ...(headerHasComments
      ? [{ field: "comment", headerName: "Comment", flex: 1, minWidth: 120 }]
      : []),
  ];

  const data_columns: any[] = [
    {
      field: "wavelength",
      headerName: "Wavelength (Angstroms)",
      flex: 1,
      minWidth: 160,
    },
    { field: "flux", headerName: "Flux", flex: 1, minWidth: 120 },
    ...(parsed?.errors
      ? [
          {
            field: "error",
            headerName: "Flux Error",
            flex: 1,
            minWidth: 120,
          },
        ]
      : []),
  ];

  const uploadFormSchema: any = {
    type: "object",
    properties: {
      group_ids: {
        type: "array",
        title: "Share with...",
        items: {
          type: "integer",
          enum: groupOptions.map((group: any) => group.id),
        },
        uniqueItems: true,
      },
      file: {
        type: "string",
        format: "data-url",
        title: "Spectrum file",
      },
      mjd: {
        type: "number",
        title: "Observation MJD",
      },
      instrument_id: {
        type: "integer",
        title: "Instrument",
        ...(instruments?.length
          ? {
              enum: instruments.map((instrument: any) => instrument.id),
            }
          : {}),
      },
      spectrum_type: {
        type: "string",
        default: defaultSpectrumType,
        title: "Spectrum type",
        enum: spectrumTypes,
      },
      ...credits.properties,
      wave_column: {
        type: "integer",
        default: 0,
        title: "0-Based Wavelength Column Index",
      },
      flux_column: {
        type: "integer",
        default: 1,
        title: "0-Based Flux Column Index",
      },
      has_fluxerr: {
        type: "string",
        default: "No",
        title: "Does your spectrum have flux errors?",
        enum: ["No", "Yes"],
      },
      user_label: {
        type: "string",
        title: "User label",
        default: "",
      },
    },
    required: [
      "file",
      "has_fluxerr",
      "mjd",
      "wave_column",
      "flux_column",
      "instrument_id",
    ],
    dependencies: {
      ...credits.dependencies,
      has_fluxerr: {
        oneOf: [
          {
            properties: {
              has_fluxerr: {
                enum: ["No"],
              },
            },
          },
          {
            properties: {
              has_fluxerr: {
                enum: ["Yes"],
              },
              fluxerr_column: {
                type: "integer",
                default: null,
                title: "0-Based Flux Error Column Index",
              },
            },
            required: ["has_fluxerr", "fluxerr_column"],
          },
        ],
      },
    },
  };

  const uiSchema: any = {
    group_ids: {
      "ui:widget": SearchableSelectWidget,
      "ui:enumNames": groupOptions.map((group: any) => group.name),
    },
    instrument_id: {
      "ui:widget": SearchableSelectWidget,
      "ui:enumNames": instruments.map(
        (instrument: any) =>
          `${
            telescopes.find((t: any) => t.id === instrument.telescope_id)?.[
              "nickname"
            ]
          } / ${instrument.name}`,
      ),
      "ui:disabled": !instruments?.length,
    },
    ...spectrumCreditsUiSchema(persistentFormData, userEnumOptions.enumNames),
    "ui:order": [
      "*",
      ...spectrumCreditsOrder,
      "wave_column",
      "flux_column",
      "has_fluxerr",
      "fluxerr_column",
      "user_label",
    ],
  };

  const parseAscii = async ({ formData }: { formData: any }) => {
    setParsed(null);
    const parsed_spectrum = dataUriToBuffer(formData.file);
    const ascii = new TextDecoder().decode(parsed_spectrum.buffer);
    const payload = {
      ascii,
      flux_column: formData.flux_column,
      wave_column: formData.wave_column,
      fluxerr_column:
        formData?.has_fluxerr === "Yes" ? formData.fluxerr_column : null,
    };
    try {
      const result = await parseASCIISpectrum(payload).unwrap();
      setParsed(result);
    } catch {
      // error notification handled by the baseQuery
    }
  };

  const uploadSpectrum = async () => {
    if (isSubmitting) {
      return;
    }
    if (!parsed) {
      dispatch(showNotification("No spectrum loaded on frontend.", "error"));
      return;
    }
    setIsSubmitting(true);
    const parsed_form = dataUriToBuffer(persistentFormData.file);
    const ascii = new TextDecoder().decode(parsed_form.buffer);
    const filename = persistentFormData.file.split(";")[1].split("name=")[1];
    const payload = {
      ascii,
      flux_column: persistentFormData.flux_column,
      wave_column: persistentFormData.wave_column,
      fluxerr_column:
        persistentFormData?.has_fluxerr === "Yes"
          ? persistentFormData.fluxerr_column
          : null,
      obj_id: route.id,
      instrument_id: persistentFormData.instrument_id,
      type: persistentFormData.spectrum_type,
      label: persistentFormData.user_label,
      // 40_587 is the MJD of the unix epoch, 86400 converts days to seconds.
      observed_at: dayjs
        .unix((persistentFormData.mjd - 40_587) * 86400)
        .utc()
        .format(),
      filename,
      ...spectrumCreditsPayload(
        persistentFormData,
        roboticObserver,
        profile?.id,
      ),
      group_ids: persistentFormData.group_ids,
    };
    try {
      await uploadASCIISpectrum(payload).unwrap();
      dispatch(showNotification("Upload successful."));
      setParsed(null);
      setPersistentFormData({
        file: undefined,
        group_ids: defaultShareGroupIds,
        mjd: undefined,
        wave_column: 0,
        flux_column: 1,
        has_fluxerr: "No",
        instrument_id: undefined,
        spectrum_type: defaultSpectrumType || "source",
        user_label: undefined,
        fluxerr_column: undefined,
        observed_by: undefined,
        reduced_by: undefined,
        pi: undefined,
        auto_report_to_tns: false,
      });
      setFormKey(Date.now());
    } catch {
      // error notification handled by the baseQuery
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Grid container spacing={3}>
      <Grid size={{ md: 4, sm: 12 }}>
        <Paper sx={{ position: "relative" }}>
          <MuiLink
            component={Link}
            to={`/source/${route.id}`}
            color="text.secondary"
            sx={{
              display: "inline-flex",
              alignItems: "center",
              gap: "4px",
              mb: "0.5rem",
            }}
          >
            <ArrowBackIcon fontSize="small" /> Back to source
          </MuiLink>
          <Typography variant="h6">
            Upload Spectrum ASCII File for&nbsp;
            <Link to={`/source/${route.id}`}>{route.id}</Link>
          </Typography>
          <Box sx={{ position: "absolute", top: 2, right: 3 }}>
            <Tooltip
              title={
                <Typography variant="body2">
                  Use this form to upload ASCII spectrum files to SkyPortal. For
                  details on allowed file formatting, see the&nbsp;
                  <Link
                    to="https://docs.skyportal.io/api#/paths/~1api~1spectrum~1parse~1ascii/post"
                    target="_blank"
                    rel="noreferrer"
                  >
                    SkyPortal API docs.
                  </Link>
                </Typography>
              }
            >
              <HelpOutlineIcon sx={{ fontSize: 20, color: "gray" }} />
            </Tooltip>
          </Box>
          {uploadedFromURL && (
            <Typography
              variant="body1"
              color="textSecondary"
              sx={{
                fontStyle: "italic",
              }}
            >
              <b>
                Form prefilled from URL parameters (the ascii file was
                downloaded, no need to upload manually).
              </b>
            </Typography>
          )}
          <Form
            schema={uploadFormSchema}
            uiSchema={uiSchema}
            validator={validator}
            onSubmit={parseAscii as any}
            transformErrors={(errors) =>
              spectrumCreditsErrors(errors, persistentFormData)
            }
            formData={persistentFormData}
            onChange={
              (({ formData }: { formData: any }) => {
                if (formData.file !== persistentFormData.file) {
                  setFormKey(Date.now());
                  setParsed(null);
                  setUploadedFromURL(false);
                } else if (
                  formData.wave_column !== persistentFormData.wave_column ||
                  formData.flux_column !== persistentFormData.flux_column ||
                  formData.fluxerr_column !==
                    persistentFormData.fluxerr_column ||
                  formData.has_fluxerr !== persistentFormData.has_fluxerr
                ) {
                  setParsed(null);
                }
                setPersistentFormData(formData);
              }) as any
            }
            key={formKey}
          >
            <Button
              secondary
              endIcon={<VisibilityIcon />}
              type="submit"
              sx={{
                position: "sticky",
                bottom: 16,
                left: "50%",
                transform: "translateX(-58%)",
                boxShadow: 2,
              }}
            >
              Preview Spectrum
            </Button>
          </Form>
        </Paper>
      </Grid>
      {parsed && (
        <Grid size={{ md: 8, sm: 12 }}>
          <Paper sx={{ position: "sticky", top: 74 }}>
            <Box
              sx={{ display: "flex", justifyContent: "space-between", mb: 2 }}
            >
              <Typography variant="h6">Spectrum Preview</Typography>
              <Button
                primary
                onClick={uploadSpectrum}
                disabled={isSubmitting}
                {...(isSubmitting
                  ? {
                      endIcon: <CircularProgress size={16} color="inherit" />,
                    }
                  : {})}
              >
                Upload Spectrum
              </Button>
            </Box>
            <Suspense fallback={<CircularProgress />}>
              <SpectrumPreview data={data} />
            </Suspense>
            <Stack spacing={1} sx={{ mt: 1 }}>
              <CollapsibleDataGrid
                title="Metadata"
                columns={header_columns}
                rows={header.map((row: any, i: number) => ({ ...row, id: i }))}
              />
              <CollapsibleDataGrid
                title="Spectrum Table"
                columns={data_columns}
                rows={data.map((row: any, i: number) => ({ ...row, id: i }))}
              />
            </Stack>
          </Paper>
        </Grid>
      )}
    </Grid>
  );
};

export default withRouter(UploadSpectrumForm);
