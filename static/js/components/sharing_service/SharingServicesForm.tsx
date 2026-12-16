import { useGetProfileQuery } from "../../ducks/profile";
import { type ReactNode, useEffect, useState } from "react";
import validator from "@rjsf/validator-ajv8";
import { withTheme } from "@rjsf/core";

import BugReportIcon from "@mui/icons-material/BugReport";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import InputLabel from "@mui/material/InputLabel";
import Typography from "@mui/material/Typography";
import Tooltip from "@mui/material/Tooltip";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import FormControl from "@mui/material/FormControl";
import FormHelperText from "@mui/material/FormHelperText";
import CircularProgress from "@mui/material/CircularProgress";

import { showNotification } from "baselayer/components/Notifications";
import FormValidationError from "../FormValidationError";

import { useAppDispatch } from "../../types/hooks";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import {
  useAddSharingServiceSubmissionMutation,
  useGetSharingServicesQuery,
} from "../../ducks/sharingServices";
import { useGetStreamsQuery } from "../../ducks/streams";
import { useGetObjClassificationsQuery } from "../../ducks/source";
import { useFetchSourceSpectraQuery } from "../../ducks/spectra";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { CustomCheckboxWidgetMuiTheme } from "../CustomCheckboxWidget";
import { userLabel } from "../../utils/format";
import { useGetUsersQuery } from "../../ducks/users";
import testingModeText from "./testingMode";
import SearchableSelectWidget from "../SearchableSelectWidget";

const Form = withTheme(CustomCheckboxWidgetMuiTheme as any);

interface SharingServicesDialogProps {
  obj_id: string;
  dialogOpen: boolean;
  setDialogOpen: (...a: any[]) => void;
  publicPage?: ReactNode;
  report?: ReactNode;
}

const SharingServicesDialog = ({
  obj_id,
  dialogOpen,
  setDialogOpen,
  publicPage,
  report,
}: SharingServicesDialogProps) => {
  const dispatch = useAppDispatch();
  const [tab, setTab] = useState(0);
  const [reportOpened, setReportOpened] = useState(false);
  const [addSharingServiceSubmission] =
    useAddSharingServiceSubmissionMutation();
  // Skipped until the dialog opens: the response is the whole user table.
  const allUsers =
    useGetUsersQuery(undefined, { skip: !dialogOpen }).data?.users ?? [];
  const { data: currentUser } = useGetProfileQuery();
  const { data: streams = [] } = useGetStreamsQuery();
  const allowedInstrumentsForSharing = useGetConfigQuery().data?.[
    "allowedInstrumentsForSharing"
  ] as string[] | undefined;
  const isNoAffiliation = !currentUser?.affiliations?.length;

  const { data: sharingServicesList = [], isLoading: loading } =
    useGetSharingServicesQuery() as { data: any[]; isLoading: boolean };
  const [selectedSharingServiceId, setSelectedSharingServiceId] =
    useState<any>(null);
  const [sendToTNS, setSendToTNS] = useState(false);
  const [sendToHermes, setSendToHermes] = useState(false);
  const [sendToTrove, setSendToTrove] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [dialogData, setDialogData] = useState<any>({});
  const [publishersEdited, setPublishersEdited] = useState(false);

  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: objClassifications = [] } = useGetObjClassificationsQuery(
    obj_id,
    { skip: !dialogOpen },
  );
  const { data: objSpectra = [] } = useFetchSourceSpectraQuery(
    { id: obj_id },
    { skip: !dialogOpen },
  );

  const selectedSharingService = sharingServicesList?.find(
    (b: any) => b.id === selectedSharingServiceId,
  );
  const allowedInstruments = selectedSharingService?.instruments
    ? instrumentList.filter(
        (instrument: any) =>
          selectedSharingService.instruments.some(
            (i: any) => i.id === instrument.id,
          ) &&
          (instrument.tns_id != null ||
            (allowedInstrumentsForSharing || []).includes(
              instrument.name?.toLowerCase(),
            )),
      )
    : [];
  const allowedInstrumentIds = allowedInstruments.map(
    (instrument: any) => instrument.id,
  );

  const defaultStreams = streams
    .filter((stream: any) =>
      (selectedSharingService?.streams || []).some(
        (s: any) => s.id === stream.id,
      ),
    )
    .sort((a: any, b: any) => a.id - b.id);
  const defaultStreamIds = defaultStreams.map((stream: any) => stream.id);

  const defaultArchivalComment = `No non-detections prior to first detection${
    defaultStreams.length
      ? ` in ${defaultStreams
          .map((stream: any) => stream.name)
          .join(", ")} alert stream${defaultStreams.length > 1 ? "s" : ""}`
      : ""
  }`;

  const coauthorLabels = (selectedSharingService?.coauthors || []).map(
    (coauthor: any) =>
      userLabel(
        allUsers.find((user: any) => user.id === coauthor.user_id),
        false,
        true,
      ),
  );

  const publishersString = (leadAuthors: string[] = []) => {
    const authors = new Map<string, string>();
    [
      ...leadAuthors,
      userLabel(currentUser, false, true),
      ...coauthorLabels,
    ].forEach((author) => {
      const key = author.split("(")[0].trim().toLowerCase();
      if (!authors.has(key)) authors.set(key, author);
    });
    return `${[...authors.values()].join(", ")} ${
      selectedSharingService?.acknowledgments || "on the behalf of ..."
    }`.replace(/\s+/g, " ");
  };

  const defaultSharersString =
    currentUser && allUsers.length > 0 ? publishersString() : null;

  useEffect(() => {
    setDialogData({});
    setPublishersEdited(false);
  }, [selectedSharingServiceId, dialogOpen]);

  useEffect(() => {
    if (!selectedSharingServiceId && sharingServicesList.length) {
      setSelectedSharingServiceId(sharingServicesList[0]?.id);
    }
  }, [sharingServicesList, selectedSharingServiceId]);

  useEffect(() => {
    setSendToTNS(
      Boolean(selectedSharingService?.enable_sharing_with_tns) &&
        !isNoAffiliation,
    );
    setSendToHermes(
      Boolean(selectedSharingService?.enable_sharing_with_hermes),
    );
    setSendToTrove(Boolean(selectedSharingService?.enable_sharing_with_trove));
  }, [selectedSharingServiceId, selectedSharingService, isNoAffiliation]);

  const handleSubmit = async ({ formData }: { formData: any }) => {
    setSubmitting(true);
    const { first_and_last_detections, remarks, ...rest } = formData;
    const result = await addSharingServiceSubmission({
      ...rest,
      ...(remarks && { remarks }),
      obj_id,
      sharing_service_id: selectedSharingServiceId,
      photometry_options: { first_and_last_detections },
      publish_to_tns: sendToTNS,
      publish_to_hermes: sendToHermes,
      publish_to_trove: sendToTrove,
    });
    if (!("error" in result)) {
      dispatch(showNotification("Successfully queued for submission."));
    }
    setSubmitting(false);
    setDialogOpen(false);
  };

  // Only what the default rule would pick from: a human classification that
  // has not been voted down.
  const reportableClassifications = [...objClassifications]
    .filter(
      (classification) =>
        classification.ml === false &&
        (classification.probability == null || classification.probability > 0),
    )
    .sort((a, b) => (a.created_at > b.created_at ? -1 : 1));

  const classificationOptions = reportableClassifications.map(
    (classification) => ({
      enum: [classification.id],
      title: `${classification.classification}${
        classification.probability != null
          ? ` (p=${classification.probability})`
          : ""
      } - ${classification.author_name} - ${classification.created_at?.slice(
        0,
        10,
      )}`,
    }),
  );

  const spectrumOptions = [...objSpectra]
    .sort((a: any, b: any) => (a.observed_at > b.observed_at ? -1 : 1))
    .map((spectrum: any) => ({
      enum: [spectrum.id],
      title: `${spectrum.instrument_name} - ${spectrum.observed_at?.slice(
        0,
        10,
      )}${spectrum.type && spectrum.type !== "source" ? ` (${spectrum.type})` : ""}`,
    }));

  const classificationLeadAuthors = () => {
    const classification =
      reportableClassifications.find(
        (c) => c.id === dialogData.tns_report_classification_id,
      ) ?? reportableClassifications[0];
    const classifier = allUsers.find(
      (user: any) => user.id === classification?.author_id,
    );
    const spectrum =
      objSpectra.find((s: any) => s.id === dialogData.tns_report_spectrum_id) ??
      [...objSpectra].sort(
        (a: any, b: any) =>
          Number(b.type === "source") - Number(a.type === "source") ||
          (a.observed_at > b.observed_at ? -1 : 1),
      )[0];
    const instrument = instrumentList.find(
      (i: any) => i.id === spectrum?.instrument_id,
    );
    const splitAuthors = (authors?: string | null) =>
      (authors || "")
        .split(/,(?![^()]*\))/)
        .map((author: string) => author.trim())
        .filter(Boolean);
    const credited = (external?: string | null, users?: any[] | null) =>
      external
        ? splitAuthors(external)
        : (users || [])
            .filter((u: any) => !u.is_bot && u.first_name && u.last_name)
            .map((u: any) => userLabel(u, false, true));
    return [
      ...(classifier && !classifier["is_bot"]
        ? [userLabel(classifier, false, true)]
        : []),
      ...splitAuthors(instrument?.tns_classification_authors),
      ...credited(spectrum?.external_pi, spectrum?.pis),
      ...credited(spectrum?.external_observer, spectrum?.observers),
      ...credited(spectrum?.external_reducer, spectrum?.reducers),
    ];
  };

  const shownPublishers = publishersEdited
    ? dialogData.publishers
    : publishersString(
        sendToTNS && dialogData.tns_report_type === "classification_report"
          ? classificationLeadAuthors()
          : [],
      );

  const formSchema: any = {
    type: "object",
    properties: {
      publishers: {
        type: "string",
        title: "Publishers",
      },
      instrument_ids: {
        type: "array",
        items: {
          type: "integer",
          enum: allowedInstrumentIds,
        },
        uniqueItems: true,
        default: allowedInstrumentIds,
        title: "Instrument(s)",
      },
      stream_ids: {
        type: "array",
        items: {
          type: "integer",
          enum: streams.map((stream: any) => stream.id),
        },
        uniqueItems: true,
        default: defaultStreamIds,
        title: "Streams (optional)",
      },
      remarks: {
        type: "string",
        title: "Remark (optional)",
        default: "",
        description: "Any additional remarks to include. Optional",
      },
      first_and_last_detections: {
        type: "boolean",
        title: "Mandatory first and last detection",
        default:
          selectedSharingService?.photometry_options
            ?.first_and_last_detections ?? true,
        description:
          "If enabled, the sharing service will not publish the data if there is no first and last detection (at least 2 detections).",
      },
      ...(sendToTNS && {
        tns_report_type: {
          type: "string",
          title: "TNS report",
          enum: ["at_report", "classification_report"],
          default: "at_report",
        },
        archival: {
          type: "boolean",
          title: "TNS Archival",
          description:
            "TNS require non-detections by default. However, reports can be sent as 'archival', excluding non-detections and requiring a comment. You can use this option after a normal report failed because non-detections were missing.",
          default: false,
        },
      }),
    },
    dependencies: {
      tns_report_type: {
        oneOf: [
          {
            properties: {
              tns_report_type: { enum: ["at_report"] },
            },
          },
          {
            properties: {
              tns_report_type: { enum: ["classification_report"] },
              ...(classificationOptions.length && {
                tns_report_classification_id: {
                  type: "integer",
                  title: "Classification to report (optional)",
                  description:
                    "Left unset, the object's most recent classification is reported.",
                  oneOf: classificationOptions,
                },
              }),
              ...(spectrumOptions.length && {
                tns_report_spectrum_id: {
                  type: "integer",
                  title: "Spectrum to report against (optional)",
                  description:
                    "Left unset, the object's most recent spectrum is used, preferring a source spectrum over a host one.",
                  oneOf: spectrumOptions,
                },
              }),
            },
          },
        ],
      },
      archival: {
        oneOf: [
          {
            properties: {
              archival: {
                enum: [false],
              },
            },
          },
          {
            properties: {
              archival: {
                enum: [true],
              },
              archival_comment: {
                type: "string",
                title: "Archival Comment",
                default: defaultArchivalComment,
              },
            },
            required: ["archival_comment"],
          },
        ],
      },
    },
    required: ["publishers", "instrument_ids"],
  };

  const uiSchema: any = {
    instrument_ids: {
      "ui:widget": SearchableSelectWidget,
      "ui:enumNames": allowedInstruments.map(
        (instrument: any) =>
          `${
            telescopeList.find(
              (telescope: any) => telescope.id === instrument.telescope_id,
            )?.["name"]
          } / ${instrument.name}`,
      ),
    },
    stream_ids: {
      "ui:widget": SearchableSelectWidget,
      "ui:enumNames": streams.map((stream: any) => stream.name),
    },
    tns_report_type: {
      "ui:enumNames": ["Discovery (AT report)", "Classification"],
    },
    tns_report_classification_id: {
      "ui:placeholder": "Most recent classification",
    },
    tns_report_spectrum_id: {
      "ui:placeholder": "Most recent spectrum",
    },
  };

  const validate = (formData: any, errors: any) => {
    if (!sendToTNS && !sendToHermes && !sendToTrove) {
      errors.__errors.push(
        "Please select at least one destination (TNS, Hermes or TROVE)",
      );
    }
    const publishers = formData.publishers ?? "";
    if (!publishers.trim()) {
      errors.publishers.addError(
        "Please specify the group you are publishing on behalf of",
      );
    }
    if (publishers === "on behalf of...") {
      errors.publishers.addError(
        "Please edit the publishers field before submitting",
      );
    }
    if (
      publishers.includes("on behalf of") &&
      !/on behalf of\s*[a-zA-Z]+/i.test(publishers)
    ) {
      errors.publishers.addError(
        "Please specify the group you are publishing on behalf of",
      );
    }
    if (formData.archival === true && !formData.archival_comment) {
      errors.archival.addError(
        "Archival comment must be defined if archival is true",
      );
    }
    return errors;
  };

  const sharingServiceForm = () => {
    if (!sharingServicesList?.length || !selectedSharingServiceId) return null;
    if (!defaultSharersString) {
      return (
        <Box sx={{ display: "flex", justifyContent: "center", mt: 2 }}>
          <CircularProgress />
        </Box>
      );
    }

    if (!allowedInstruments.length) {
      return (
        <FormValidationError message="This sharing service has no allowed instruments, edit it before submitting" />
      );
    }

    return (
      <Form
        key={selectedSharingServiceId}
        schema={formSchema}
        uiSchema={uiSchema}
        formData={{ ...dialogData, publishers: shownPublishers }}
        onChange={({ formData: next }: any) => {
          if (next.publishers !== shownPublishers) setPublishersEdited(true);
          setDialogData(next);
        }}
        validator={validator as any}
        onSubmit={handleSubmit as any}
        disabled={submitting}
        customValidate={validate}
      />
    );
  };

  return (
    <Dialog
      open={dialogOpen}
      onClose={() => setDialogOpen(false)}
      keepMounted={reportOpened}
      maxWidth={tab === 2 ? "md" : "sm"}
      fullWidth={tab === 2}
      slotProps={{ transition: { onExited: () => setTab(0) } }}
    >
      {publicPage && (
        <Tabs
          value={tab}
          onChange={(_, value) => {
            setTab(value);
            if (value === 2) setReportOpened(true);
          }}
          sx={{ px: 3, borderBottom: 1, borderColor: "divider" }}
        >
          <Tab label="Services" />
          <Tab label="Public page" />
          {report && <Tab label="Draft report" />}
        </Tabs>
      )}
      {reportOpened && (
        <Box sx={{ display: tab === 2 ? "contents" : "none" }}>{report}</Box>
      )}
      {tab === 1 && publicPage}
      {tab === 0 && (
        <>
          <DialogTitle>
            <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
              Send to
              <Tooltip
                title={
                  isNoAffiliation && (
                    <h3>
                      Warning: You have no affiliation(s), you should set your
                      affiliation(s) in your profile before submitting to TNS
                    </h3>
                  )
                }
              >
                <div>
                  <Chip
                    label="TNS"
                    clickable
                    onClick={() => setSendToTNS(!sendToTNS)}
                    color={sendToTNS ? "primary" : "default"}
                    variant={sendToTNS ? "filled" : "outlined"}
                    disabled={
                      isNoAffiliation ||
                      !selectedSharingService?.enable_sharing_with_tns
                    }
                  />
                </div>
              </Tooltip>
              <Tooltip
                title={
                  <h3>
                    HERMES is a Message Exchange Service for Multi-Messenger
                    Astronomy. Click{" "}
                    <a
                      href="https://hermes.lco.global/about"
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      here
                    </a>{" "}
                    for more information.
                  </h3>
                }
              >
                <Chip
                  label="Hermes"
                  clickable
                  onClick={() => setSendToHermes(!sendToHermes)}
                  color={sendToHermes ? "primary" : "default"}
                  variant={sendToHermes ? "filled" : "outlined"}
                  disabled={!selectedSharingService?.enable_sharing_with_hermes}
                />
              </Tooltip>
              <Tooltip
                title={
                  <h3>
                    TROVE is a Treasure Trove of Optical Variables and Explosive
                    transients. Click{" "}
                    <a
                      href="https://datatrove.as.arizona.edu"
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      here
                    </a>{" "}
                    for more information.
                  </h3>
                }
              >
                <Chip
                  label="TROVE"
                  clickable
                  onClick={() => setSendToTrove(!sendToTrove)}
                  color={sendToTrove ? "primary" : "default"}
                  variant={sendToTrove ? "filled" : "outlined"}
                  disabled={!selectedSharingService?.enable_sharing_with_trove}
                />
              </Tooltip>
            </Box>
          </DialogTitle>
          <DialogContent>
            <FormControl
              sx={{ mt: 1 }}
              fullWidth
              required
              error={!sharingServicesList?.length && !loading}
            >
              <InputLabel id="sharingServiceSelectLabel">
                Sharing Service
              </InputLabel>
              <Select
                inputProps={{ MenuProps: { disableScrollLock: true } }}
                labelId="sharingServiceSelectLabel"
                label="Sharing Service"
                value={selectedSharingServiceId || ""}
                onChange={(e) => setSelectedSharingServiceId(e.target.value)}
              >
                {sharingServicesList?.map((sharingService: any) => (
                  <MenuItem value={sharingService.id} key={sharingService.id}>
                    <Box
                      sx={{ display: "flex", alignItems: "center", gap: 0.5 }}
                    >
                      {sharingService.testing === true && (
                        <Tooltip
                          title={
                            <Box sx={{ fontSize: "0.8rem", fontWeight: 500 }}>
                              Testing mode:
                              {testingModeText(sharingService).map((line) => (
                                <div key={line}>- {line}</div>
                              ))}
                            </Box>
                          }
                          placement="right"
                        >
                          <BugReportIcon sx={{ color: "orange" }} />
                        </Tooltip>
                      )}
                      <Typography variant="body1">
                        {sharingService.name}
                      </Typography>
                    </Box>
                  </MenuItem>
                ))}
              </Select>
              {!sharingServicesList?.length && !loading && (
                <FormHelperText>No sharing service available.</FormHelperText>
              )}
            </FormControl>
            {sharingServiceForm()}
          </DialogContent>
        </>
      )}
    </Dialog>
  );
};

export default SharingServicesDialog;
