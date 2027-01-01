import ObservationLogPanel from "./ObservationLogPanel";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetProfileQuery, useIsReadOnly } from "../../ducks/profile";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useActiveTeam } from "../../ducks/teams";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import { useGetObservingRunsQuery } from "../../ducks/observingRuns";
import React, {
  useEffect,
  useState,
  useMemo,
  useCallback,
  Suspense,
} from "react";
import { Link, useSearchParams } from "react-router-dom";

import { makeStyles } from "tss-react/mui";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import { alpha } from "@mui/material/styles";
import { deepPurple, teal } from "@mui/material/colors";
import SendOutlinedIcon from "@mui/icons-material/SendOutlined";
import Alert from "@mui/material/Alert";
import Grid from "@mui/material/Grid";
import Tooltip from "@mui/material/Tooltip";
import Accordion from "@mui/material/Accordion";
import AccordionSummary from "@mui/material/AccordionSummary";
import AccordionDetails from "@mui/material/AccordionDetails";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Typography from "@mui/material/Typography";

import CircularProgress from "@mui/material/CircularProgress";
import Menu from "@mui/material/Menu";
import Divider from "@mui/material/Divider";
import ListItemIcon from "@mui/material/ListItemIcon";
import SearchIcon from "@mui/icons-material/Search";
import PictureAsPdfOutlinedIcon from "@mui/icons-material/PictureAsPdfOutlined";
import FormatListBulletedOutlinedIcon from "@mui/icons-material/FormatListBulletedOutlined";
import MenuItem from "@mui/material/MenuItem";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import useMediaQuery from "@mui/material/useMediaQuery";
import KeyboardArrowLeftIcon from "@mui/icons-material/KeyboardArrowLeft";
import KeyboardArrowRightIcon from "@mui/icons-material/KeyboardArrowRight";
import DisplaySettingsIcon from "@mui/icons-material/DisplaySettings";

import withRouter from "../withRouter";

import CopyPhotometryDialog from "./CopyPhotometryDialog";
import SourceNotebookDialog from "./notebook/SourceNotebookDialog";
import ClassificationList from "../classification/ClassificationList";
import ClassificationForm from "../classification/ClassificationForm";
import EmptyText from "../EmptyText";
import ShowClassification from "../classification/ShowClassification";
import ShowSummaries, { latestSummary } from "../summary/ShowSummaries";
import SurveyLinkList from "./SurveyLinkList";
import SourcePapers from "./SourcePapers";
import StarList from "../StarList";
import FollowupRequestForm from "../followup_request/FollowupRequestForm";
import FollowupRequestLists from "../followup_request/FollowupRequestLists";
import AssignmentForm from "../observing_run/AssignmentForm";
import AssignmentList from "../observing_run/AssignmentList";
import { awaitingItems } from "../classification_queue/AwaitingWarning";
import SourceNotification from "./SourceNotification";
import DisplayPhotStats from "./DisplayPhotStats";
import EditSourceGroups from "./EditSourceGroups";
import SavedGroupChips from "../group/SavedGroupChips";
import SimilarSources from "./SimilarSources";
import SimilarObjects from "./SimilarObjects";
import { emptyChipSx } from "./EditDialog";
import SourceAcknowledgment from "./SourceAcknowledgment";
import SourceAlias from "./SourceAlias";
import SourceOrigin from "./SourceOrigin";
import SourceMPCAssociation from "./SourceMPCAssociation";
import SourceTNSAssociation from "./SourceTNSAssociation";
import UpdateSourceGCNCrossmatch from "./UpdateSourceGCNCrossmatch";
import UpdateSourceSummary from "./UpdateSourceSummary";
import UpdateSourceT0 from "./UpdateSourceT0";
import WithholdFromTNS from "./WithholdFromTNS";
import AssociatedObjs, { LinkedObjChip } from "./AssociatedObjs";
import StartBotSummary from "../StartBotSummary";
import SourceGCNCrossmatchList from "./SourceGCNCrossmatchList";
import SourceRedshift from "./SourceRedshift";
import SourceCandidatesHistory from "./SourceCandidatesHistory";
import CommentPanel from "../comment/CommentPanel";
import { INTERESTED_CHANNEL } from "../comment/channels";
import {
  useCommentPanel,
  useCommentTarget,
} from "../../contexts/CommentPanelContext";
import SourceInterests from "./SourceInterests";
import RequestDataAccess from "./RequestDataAccess";
import UnsharedSpectra from "./UnsharedSpectra";
import { useGetDataAvailabilityQuery } from "../../ducks/dataAccessRequests";
import ShowSummaryHistory from "../summary/ShowSummaryHistory";
import AnnotationsTable from "./AnnotationsTable";
import XrayUploadDialog from "./XrayUploadDialog";
import AllocationTriggers from "../followup_request/AllocationTriggers";
import GcnNotesTable from "../gcn/GcnNotesTable";
import AnalysisList from "../analysis/AnalysisList";
import AnalysisSummaryCards from "../analysis/AnalysisSummaryCards";
import AnalysisForm from "../analysis/AnalysisForm";
import SourceSaveHistory from "./SourceSaveHistory";
import PhotometryTable from "../photometry/PhotometryTable";
import FavoritesButton from "../listing/FavoritesButton";
import SourceAnnotationButtons from "./SourceAnnotationButtons";
import Reminders from "../Reminders";
import QuickSaveButtons from "./QuickSaveSource";
import SourceSkeleton from "./SourceSkeleton";
import Button from "../Button";

import ObjectTags from "../ObjectTags";
import { type Spectrum, useFetchSourceSpectraQuery } from "../../ducks/spectra";
import { useFetchSourcePhotometryQuery } from "../../ducks/photometry";
import useAssociatedSpectra from "./useAssociatedSpectra";
import {
  useGetSourceQuery,
  useGetAssociatedGcnsQuery,
  useGetSourcePositionQuery,
  useAddSourceViewMutation,
  useConfirmSourceDuplicateMutation,
} from "../../ducks/source";

import PhotometryPlot from "../plot/PhotometryPlot";
import { DEFAULT_PLOT_AXES } from "../plot/plotAxes";
import SpectraPlot from "../plot/SpectraPlot";
import SpectraPlotSkeleton from "../plot/SpectraPlotSkeleton";
import PhotometryMagsys from "../photometry/PhotometryMagsys";
import SourcePublish from "./source_publish/SourcePublish";
import ValencyPublish from "./source_publish/ValencyPublish";
import SourceCoordinates from "./SourceCoordinates";
import SharingServicesDialog from "../sharing_service/SharingServicesForm";
import ThumbnailList from "../thumbnail/ThumbnailList";
import {
  useGetInstrumentFormsQuery,
  useGetInstrumentsQuery,
} from "../../ducks/instruments";
import {
  useGetBrokerHostsQuery,
  useGetBrokersQuery,
} from "../../ducks/brokers";
import SourceHost from "./SourceHost";
import TrackCandidateSummary from "../moving_object/TrackCandidateSummary";
import { surveyOf } from "../candidate/candidateSurvey";
import { astrometryFromAnnotations } from "./epochAstrometry";
import { readXrayDataset } from "./xrayPhotometry";
import FieldLabel from "./FieldLabel";
import HoverAction from "./HoverAction";
import { SourceCatalogMatches } from "../spatial_catalog/CatalogSearch";
import softButtonsSx from "../softButtons";
import {
  resolveSourceView,
  type SciencePresetId,
  type SourceSectionId,
} from "./sourcePresets";
import { useSourceViewPrefs } from "./useSourceViewPrefs";
import SourceViewBar from "./SourceViewBar";

const VegaHR = React.lazy(() => import("../plot/VegaHR"));
const EpochAstrometryPanel = React.lazy(() => import("./EpochAstrometryPanel"));

const CentroidPlot = React.lazy(
  () => import(/* webpackChunkName: "CentroidPlot" */ "../plot/CentroidPlot"),
);

export const useSourceStyles = makeStyles()((theme) => ({
  header: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    columnGap: "0.25rem",
    marginBottom: "0.25rem",
  },
  name: {
    lineHeight: "1em",
    fontSize: "200%",
    fontWeight: "900",
    color:
      theme.palette.mode === "dark"
        ? theme.palette.secondary.main
        : theme.palette.primary.main,
    display: "inline-block",
    padding: 0,
    margin: 0,
  },
  flexRow: {
    display: "flex",
    flexDirection: "row",
    width: "100%",
  },
  flexColumn: {
    display: "flex",
    flexDirection: "column",
    width: "100%",
  },
  accordionSummary: {
    "&>div": {
      display: "flex",
      justifyContent: "flex-start",
      gap: "0.5rem",
      alignItems: "center",
    },
  },
  headerButton: {
    marginLeft: "auto",
    marginRight: theme.spacing(1),
    height: "1.75rem",
  },
  emptyBand: {
    "&:has(.MuiAccordionDetails-root [data-section-empty]:only-child)": {
      flexDirection: "row",
      alignItems: "center",
      backgroundColor: alpha(theme.palette.text.primary, 0.04),
      boxShadow: "none",
      "& .MuiAccordionSummary-root": { pointerEvents: "none" },
      "& .MuiAccordionSummary-expandIconWrapper": { display: "none" },
      "& .MuiCollapse-root": {
        flex: 1,
        minWidth: 0,
        height: "auto !important",
        visibility: "visible",
      },
      "& .MuiAccordionDetails-root": { padding: "0 1rem 0 0" },
      "& [data-section-empty]": { textAlign: "right", padding: 0 },
    },
  },
  accordionHeading: {
    fontSize: "1.25rem",
    fontWeight: theme.typography.fontWeightRegular,
  },
  nestedTable: {
    "& .MuiDataGrid-root .MuiTypography-h6": { fontSize: "1rem" },
  },
  tableSection: {
    "& .MuiDataGrid-root": { border: 0 },
    "& .MuiDataGrid-root .MuiDataGrid-toolbar": {
      paddingInline: theme.spacing(1),
    },
    "& .MuiDataGrid-root .MuiTypography-h6": {
      fontWeight: theme.typography.fontWeightRegular,
    },
  },
  accordionPlot: {
    padding: 0,
    margin: 0,
    width: "100%",
  },
  buttonContainer: {
    display: "flex",
    flexFlow: "wrap",
    alignItems: "center",
    gap: "0.5rem",
    padding: "0.5rem 1rem 1rem 1rem",
  },
  plotContainer: {
    padding: 0,
    minWidth: "100%",
    height: "100%",
    paddingBottom: "0.75rem",
  },
  container: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: "0.25rem",
  },
  rowInfo: {
    display: "flex",
    flexDirection: "row",
    alignItems: "center",
    minHeight: theme.spacing(4),
    "& > .MuiChip-root + *": { marginLeft: theme.spacing(0.5) },
  },
  dmdlInfo: {
    flexWrap: "wrap",
    columnGap: "0.5rem",
    "& > div": {
      display: "flex",
      alignItems: "center",
      minHeight: theme.spacing(4),
    },
  },
  sourceCandidates: {
    marginLeft: "0.1rem",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
  },
}));

const LinkedObjsRow = ({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) => (
  <Box
    sx={{
      flexBasis: "100%",
      display: "flex",
      alignItems: "center",
      minHeight: 32,
    }}
  >
    <FieldLabel>{label}</FieldLabel>
    <Box
      sx={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: "0.25rem 0.5rem",
      }}
    >
      {children}
    </Box>
  </Box>
);

interface SourceContentProps {
  source: any;
}

const OBSERVATION_LOG_ORIGIN = "MNTLEAF_OBSERVATION_LOG";

const MICROLENSING_ORIGINS = [
  "BAGLE",
  "OGLE",
  "MOA",
  "KMTNET",
  "PRIME",
  "PUZLE",
];

function microlensingMetric(value: unknown, keys: string[]): number | null {
  if (!value || typeof value !== "object") return null;
  for (const [key, field] of Object.entries(value)) {
    if (keys.includes(key.toLowerCase().replace(/[^a-z0-9]/g, ""))) {
      const numeric =
        typeof field === "number"
          ? field
          : typeof field === "string" && field.trim()
            ? Number(field)
            : NaN;
      if (Number.isFinite(numeric) && numeric > 0) return numeric;
    }
    const nested = microlensingMetric(field, keys);
    if (nested != null) return nested;
  }
  return null;
}

const STACKED_ORDER: Partial<
  Record<SourceSectionId, number | { xs: number; md: number }>
> = {
  cutouts: 10,
  comments: 11,
  annotations: { xs: 100, md: 11 },
  gcn_notes: { xs: 101, md: 12 },
  followup: 200,
  forced_photometry: 201,
  observing_run: 202,
  analysis: 203,
};

const SourceContent = ({ source }: SourceContentProps) => {
  const { classes } = useSourceStyles() as { classes: any };

  const { data: currentUser } = useGetProfileQuery();
  const isReadOnly = useIsReadOnly();
  const notebookEnabled =
    useGetConfigQuery().data?.["notebookEnabled"] === true;
  const teamFeatures = useActiveTeam().activeTeam?.features ?? [];
  const [searchParams, setSearchParams] = useSearchParams();
  const urlPreset = searchParams.get("preset");
  const {
    sciencePreset,
    uiMode,
    autoAdaptSourcePreset,
    showSourceViews,
    setSciencePreset,
    setUiMode,
    setShowSourceViews,
  } = useSourceViewPrefs();
  const { data: photometry } = useFetchSourcePhotometryQuery({ id: source.id });
  // photometry_exists counts stored points only, not those the broker serves.
  const hasPhotometry = source.photometry_exists || Boolean(photometry?.length);
  const xrayDatasets = useMemo(
    () =>
      (source.annotations ?? []).flatMap(
        ({ obj_id, origin, data }: Record<string, unknown>) =>
          obj_id === source.id ? (readXrayDataset(origin, data) ?? []) : [],
      ),
    [source.id, source.annotations],
  );
  const canUploadXray =
    !isReadOnly && Boolean(currentUser?.permissions?.includes("Annotate"));
  const trackId = source.annotations?.find(
    (annotation: any) => annotation.data?.track_id != null,
  )?.data.track_id;
  const trackBrokerId = source.candidates?.find(
    (candidate: any) => candidate.filter?.broker_id != null,
  )?.filter.broker_id;
  const isMovingObject = Boolean(source.is_roid) || trackId != null;
  const designation =
    trackId ?? (source.id.startsWith("sso_") ? source.mpc_name : null);
  const view = useMemo(
    () =>
      resolveSourceView({
        userPreset: sciencePreset,
        urlPreset,
        uiMode,
        autoAdapt: autoAdaptSourcePreset,
        isRoid: isMovingObject,
      }),
    [sciencePreset, urlPreset, uiMode, autoAdaptSourcePreset, isMovingObject],
  );
  const isGuided = view.uiMode === "guided";
  const isExpert = view.uiMode === "expert";
  const isSolarSystem = view.presetId === "solar_system";
  const isVariables = view.presetId === "variables";
  const viewKey = `${view.presetId}-${view.uiMode}`;
  const showXrayUpload = canUploadXray && !view.hideExtragalacticHeader;
  const hasAnyPhotometry = hasPhotometry || xrayDatasets.length > 0;
  const [xrayUploadOpen, setXrayUploadOpen] = useState(false);

  const handleSelectPreset = useCallback(
    (nextPreset: SciencePresetId) => {
      const next = new URLSearchParams(searchParams);
      next.delete("preset");
      if (!isMovingObject || !autoAdaptSourcePreset) {
        setSciencePreset(nextPreset);
      } else if (nextPreset !== "solar_system") {
        next.set("preset", nextPreset);
      }
      setSearchParams(next, { replace: true });
    },
    [
      setSciencePreset,
      isMovingObject,
      autoAdaptSourcePreset,
      searchParams,
      setSearchParams,
    ],
  );

  const groups = ((useGetGroupsQuery().data?.all ?? null) || []).filter(
    (g: any) => !g.single_user_group,
  );
  const {
    currentData: spectra,
    isFetching: fetchingSpectra,
    isError: failedSpectra,
  } = useFetchSourceSpectraQuery({ id: source.id });
  const associatedSpectra = useAssociatedSpectra(
    source.id,
    source.associated_objs,
  );
  const plottedSpectra = useMemo(() => {
    const dataKey = ({ wavelengths, fluxes }: Spectrum) =>
      JSON.stringify([wavelengths, fluxes]);
    const associated = new Map(
      associatedSpectra.spectra.map((spectrum) => [
        dataKey(spectrum),
        spectrum,
      ]),
    );
    spectra?.forEach((spectrum) => associated.delete(dataKey(spectrum)));
    return [...(spectra ?? []), ...associated.values()];
  }, [spectra, associatedSpectra.spectra]);
  const waitingForSpectra =
    (fetchingSpectra && spectra === undefined) || associatedSpectra.isLoading;
  // Spectra exist that the viewer cannot open: "no spectrum exists" would be
  // the wrong thing to say, and there is something to ask for.
  const { data: dataAvailability } = useGetDataAvailabilityQuery(source.id, {
    skip: !source.id,
  });
  const { data: associatedGcnsData } = useGetAssociatedGcnsQuery(source.id, {
    skip: view.hideExtragalacticHeader,
  });
  const unsharedSpectraCount = dataAvailability?.spectra?.length ?? 0;
  const associatedGCNs = associatedGcnsData?.["gcns"];

  const { data: brokers = [] } = useGetBrokersQuery();
  const { data: brokerHosts } = useGetBrokerHostsQuery([source.id], {
    skip: view.hideExtragalacticHeader,
  });
  const brokerHost = brokerHosts?.[source.id];
  const primaryHostRedshift = source.host
    ? source.host.redshift
    : brokerHost?.z_type === "spectroscopic"
      ? brokerHost.z
      : null;
  const spectraRedshift = source.redshift ?? primaryHostRedshift ?? 0;
  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: instrumentFormParams = {} } = useGetInstrumentFormsQuery();
  // Only runs a target can still be assigned to; the full history is a couple
  // of megabytes and nothing on this page shows it.
  const { data: observingRunList = [] } = useGetObservingRunsQuery(
    {
      upcomingOnly: true,
    },
    { skip: view.hidden.has("observing_run") },
  );
  const { data: taxonomyList = [] } = useGetTaxonomiesQuery();

  const [copyPhotometryDuplicate, setCopyPhotometryDuplicate] =
    useState<any>(null);
  const [confirmSourceDuplicate] = useConfirmSourceDuplicateMutation();
  const [sendToDialogOpen, setSendToDialogOpen] = useState(false);
  const plotAxes = useState(DEFAULT_PLOT_AXES);

  // Needed for buttons that open popover menus, indicates where the popover should be anchored
  // (where it will appear on the screen)
  const [anchorElObserving, setAnchorElObserving] =
    useState<HTMLElement | null>(null);

  const [showStarList, setShowStarList] = useState(false);
  const [showPhotometry, setShowPhotometry] = useState(false);
  const [showNotebook, setShowNotebook] = useState(false);
  const [followupExpanded, setFollowupExpanded] = useState(
    () => !view.collapsed.has("followup"),
  );
  useEffect(() => {
    setFollowupExpanded(!view.collapsed.has("followup"));
  }, [viewKey, view.collapsed]);
  const epochAstrometry = useMemo(
    () => astrometryFromAnnotations(source.id, source.annotations ?? []),
    [source.id, source.annotations],
  );
  const closePhotometryTable = useCallback(() => setShowPhotometry(false), []);
  const [rightPanelVisible, setRightPanelVisible] = useState(true);
  const [analysisDialogOpen, setAnalysisDialogOpen] = useState(false);
  const [addClassificationOpen, setAddClassificationOpen] = useState(false);
  const [notificationOpen, setNotificationOpen] = useState(false);
  const commentPanel = useCommentPanel();
  useCommentTarget(isReadOnly ? null : { type: "source", id: source.id });
  const [magsys, setMagsys] = useState("ab");
  const [showExtinctionCorrection, setShowExtinctionCorrection] =
    useState(false);

  const downSm = useMediaQuery((theme: any) => theme.breakpoints.down("sm"));
  const downMd = useMediaQuery((theme: any) => theme.breakpoints.down("md"));
  const downLg = useMediaQuery((theme: any) => theme.breakpoints.down("lg"));

  const alertBroker = brokers.find(
    (b) =>
      b.active && b.capabilities?.["query_alerts"] && b.default_alert_search,
  );
  const hostBroker = brokers.find((b) => b.active && b.default_crossmatch);
  const hasSimilarityBroker = brokers.some(
    (b) => b.active && b.capabilities?.["similar_objects"],
  );

  const sourceDuplicatesWithoutAssociatedObjs = useMemo(
    () =>
      source.duplicates?.filter(
        (d: any) =>
          !(source.associated_objs || []).some(
            (a: any) => a.obj_id === d.obj_id,
          ),
      ) ?? [],
    [source.duplicates, source.associated_objs],
  );

  const awaiting = awaitingItems(source, instrumentList, instrumentFormParams);

  const microlensingAnnotations = MICROLENSING_ORIGINS.flatMap((origin) =>
    (source.annotations ?? []).filter(
      (annotation: any) => annotation.origin?.toUpperCase() === origin,
    ),
  );
  const annotationMetric = (keys: string[]) =>
    microlensingAnnotations
      .map((annotation: any) => microlensingMetric(annotation.data, keys))
      .find((value: number | null) => value !== null) ?? null;
  const einsteinTime = annotationMetric(["te", "tedays", "einsteintimescale"]);
  const annotatedT0 = annotationMetric(["t0", "t0mjd", "timeofmaximum"]);

  const spectrumAnnotations: any[] = [];
  if (spectra) {
    spectra.forEach((spec: any) => {
      spec.annotations.forEach((annotation: any) => {
        // `annotation` is frozen RTK Query cache data — build a new object with
        // the extra field rather than mutating it (`Object is not extensible`).
        spectrumAnnotations.push({
          ...annotation,
          spectrum_observed_at: spec.observed_at,
        });
      });
    });
  }

  const showSummary =
    currentUser?.id && !currentUser?.preferences?.["hideSourceSummary"];
  const showAISummaries = (currentUser?.preferences?.["showAISourceSummary"] ||
    false) as any;
  const noSummary = !latestSummary(source.summary_history, showAISummaries);
  const summaryActions = (chip = false) => (
    <>
      <UpdateSourceSummary
        source={source}
        showAISummaries={showAISummaries}
        chip={chip}
        readOnly={isReadOnly}
      />
      {!isReadOnly &&
        (source.comments?.length > 0 || source.classifications?.length > 0) && (
          <StartBotSummary obj_id={source.id} />
        )}
    </>
  );

  // associatedGCNs is an array of dateobs
  // source.gcn_crossmatch is an array of objects with dateobs
  // we want to combine these two arrays into one array of dateobs deduplicated
  // and sorted by date in descending order
  const gcn_crossmatches = (associatedGCNs || [])
    .concat((source.gcn_crossmatch || []).map((gcn: any) => gcn.dateobs))
    .filter(
      (gcn: any, index: number, self: any[]) => self.indexOf(gcn) === index,
    )
    .sort((a: any, b: any) => new Date(b).getTime() - new Date(a).getTime());

  const { data: adjustedPosition } = useGetSourcePositionQuery(source.id);
  const sourceWithPosition = useMemo(
    () => ({ ...source, adjusted_position: adjustedPosition }),
    [source, adjustedPosition],
  );

  const rightSectionNodes: Partial<
    Record<
      SourceSectionId,
      { fullWidth?: boolean; node: React.ReactNode } | undefined
    >
  > = {
    annotations: {
      node: (
        <Paper
          key={`annotations-${viewKey}`}
          id="annotations-content"
          className={`${classes.flexColumn} ${classes.tableSection}`}
        >
          <AnnotationsTable
            title="Auto-annotations"
            defaultOpen={!view.collapsed.has("annotations")}
            annotations={source.annotations?.filter(
              (annotation: any) =>
                !annotation.origin?.startsWith(OBSERVATION_LOG_ORIGIN),
            )}
            spectrumAnnotations={spectrumAnnotations}
          >
            {!isReadOnly && isExpert && !isSolarSystem && (
              <div style={{ padding: "0.25rem 1rem 1rem" }}>
                <SourceAnnotationButtons source={source} />
              </div>
            )}
          </AnnotationsTable>
        </Paper>
      ),
    },
    gcn_notes:
      source?.gcn_notes?.length > 0
        ? {
            fullWidth: true,
            node: (
              <Paper
                key={`gcn_notes-${viewKey}`}
                className={`${classes.flexColumn} ${classes.tableSection}`}
              >
                <GcnNotesTable
                  title="GCN Notes"
                  defaultOpen={!view.collapsed.has("gcn_notes")}
                  gcnNotes={source.gcn_notes}
                />
              </Paper>
            ),
          }
        : undefined,
    comments:
      !isReadOnly && commentPanel.inline
        ? {
            node: <CommentPanel inline />,
          }
        : undefined,
    classifications: {
      fullWidth: true,
      node: (
        <>
          <Accordion
            key={`classifications-${viewKey}`}
            defaultExpanded={!view.collapsed.has("classifications")}
            disableGutters
            className={classes.flexColumn}
            data-testid="source-classifications"
          >
            <AccordionSummary
              component="div"
              expandIcon={<ExpandMoreIcon />}
              aria-controls="classifications-content"
              sx={softButtonsSx}
            >
              <Typography className={classes.accordionHeading}>
                Classifications
              </Typography>
              {!isReadOnly && (
                <Button
                  secondary
                  size="small"
                  data-testid="addClassificationButton"
                  className={classes.headerButton}
                  onClick={(e: any) => {
                    e.stopPropagation();
                    setAddClassificationOpen(true);
                  }}
                >
                  Add
                </Button>
              )}
            </AccordionSummary>
            <AccordionDetails>
              <ClassificationList obj={source} />
            </AccordionDetails>
          </Accordion>
          <Dialog
            open={addClassificationOpen}
            onClose={() => setAddClassificationOpen(false)}
            maxWidth="sm"
            fullWidth
          >
            <DialogTitle>Add classification</DialogTitle>
            <DialogContent>
              <div style={{ paddingTop: 8 }}>
                <ClassificationForm
                  obj_id={source.id}
                  taxonomyList={taxonomyList}
                  onSuccess={() => setAddClassificationOpen(false)}
                />
              </div>
            </DialogContent>
          </Dialog>
        </>
      ),
    },
    centroid: {
      node: (
        <Accordion
          key={`centroid-${viewKey}`}
          defaultExpanded={!view.collapsed.has("centroid")}
          disableGutters
          className={`${classes.flexColumn} ${classes.emptyBand}`}
        >
          <AccordionSummary
            expandIcon={<ExpandMoreIcon />}
            aria-controls="centroidplot-content"
            id="centroidplot-header"
          >
            <Typography className={classes.accordionHeading}>
              Centroid Plot
            </Typography>
          </AccordionSummary>
          <AccordionDetails>
            <Suspense fallback={<CircularProgress color="secondary" />}>
              <CentroidPlot
                sourceId={source.id}
                plotStyle={{ height: "50vh" }}
              />
              <SourceCatalogMatches
                ra={source.ra ?? null}
                dec={source.dec ?? null}
                enabled={Boolean(currentUser?.id)}
              />
            </Suspense>
          </AccordionDetails>
        </Accordion>
      ),
    },
    similar_objects: hasSimilarityBroker
      ? {
          node: (
            <Accordion
              key={`similar_objects-${viewKey}`}
              defaultExpanded={!view.collapsed.has("similar_objects")}
              disableGutters
              className={`${classes.flexColumn} ${classes.emptyBand}`}
            >
              <AccordionSummary
                expandIcon={<ExpandMoreIcon />}
                aria-controls="similar-objects-content"
                id="similar-objects-header"
              >
                <Typography className={classes.accordionHeading}>
                  Similar Objects
                </Typography>
              </AccordionSummary>
              <AccordionDetails>
                <SimilarObjects objId={source.id} />
              </AccordionDetails>
            </Accordion>
          ),
        }
      : undefined,
    hr_diagram: {
      node: (
        <Accordion
          key={`hr_diagram-${viewKey}`}
          defaultExpanded={!view.collapsed.has("hr_diagram")}
          disableGutters
          className={`${classes.flexColumn} ${classes.emptyBand}`}
        >
          <AccordionSummary
            expandIcon={<ExpandMoreIcon />}
            aria-controls="hr-diagram-content"
            id="hr-diagram-header"
          >
            <Typography className={classes.accordionHeading}>
              HR Diagram
            </Typography>
          </AccordionSummary>
          <AccordionDetails data-testid={`hr_diagram_${source.id}`}>
            {source.color_magnitude?.length ? (
              <Suspense fallback={<CircularProgress color="secondary" />}>
                <VegaHR
                  data={source.color_magnitude}
                  width={300}
                  height={300}
                />
              </Suspense>
            ) : (
              <EmptyText section>No color-magnitude data yet.</EmptyText>
            )}
          </AccordionDetails>
        </Accordion>
      ),
    },
    notifications: !isReadOnly
      ? {
          node: (
            <>
              <Accordion
                key={`notifications-${viewKey}`}
                defaultExpanded={!view.collapsed.has("notifications")}
                disableGutters
                className={classes.flexColumn}
              >
                <AccordionSummary
                  component="div"
                  expandIcon={<ExpandMoreIcon />}
                  aria-controls="notifications-content"
                  sx={softButtonsSx}
                >
                  <Typography className={classes.accordionHeading}>
                    Source Notification
                  </Typography>
                  <Button
                    secondary
                    size="small"
                    data-testid="sourceNotificationButton"
                    className={classes.headerButton}
                    onClick={(e: any) => {
                      e.stopPropagation();
                      setNotificationOpen(true);
                    }}
                  >
                    Notify
                  </Button>
                </AccordionSummary>
                <AccordionDetails>
                  <Box className={classes.nestedTable}>
                    <Reminders resourceId={source.id} resourceType="source" />
                  </Box>
                </AccordionDetails>
              </Accordion>
              <Dialog
                open={notificationOpen}
                onClose={() => setNotificationOpen(false)}
                maxWidth="sm"
                fullWidth
              >
                <DialogTitle>Send notification</DialogTitle>
                <DialogContent>
                  <SourceNotification
                    sourceId={source.id}
                    onSuccess={() => setNotificationOpen(false)}
                  />
                </DialogContent>
              </Dialog>
            </>
          ),
        }
      : undefined,
  };

  const stacked = downLg || !rightPanelVisible;
  const rightPanelContent = (
    <>
      {view.rightOrder.map((sectionId, idx) => {
        const entry = rightSectionNodes[sectionId];
        if (!entry) return null;
        return (
          <Grid
            key={sectionId}
            size={entry.fullWidth ? 12 : { xs: 12, lg: 6 }}
            sx={{
              order: stacked
                ? (STACKED_ORDER[sectionId] ?? 110 + idx)
                : idx + 1,
            }}
          >
            {entry.node}
          </Grid>
        );
      })}
    </>
  );

  const cutoutsBelow = view.leftOrder.includes("cutouts");
  const cutouts = (
    <ThumbnailList
      ra={source.ra}
      dec={source.dec}
      thumbnails={source.thumbnails}
      show2Mass={
        !view.hideExtragalacticHeader && teamFeatures.includes("2mass")
      }
      objID={source.id}
      size="100%"
      minSize={rightPanelVisible || downLg ? "6rem" : "10rem"}
      titleSize={downSm ? "0.55rem" : undefined}
      useGrid={false}
      columns={rightPanelVisible || downLg ? 3 : 6}
      noMargin
      archival={!isSolarSystem}
    />
  );
  const hasAlertCutouts = source.thumbnails?.some(({ type }: any) =>
    ["new", "ref", "sub", "cutout"].includes(type),
  );
  const leftSectionNodes: Partial<Record<SourceSectionId, React.ReactNode>> = {
    cutouts: (!isSolarSystem || hasAlertCutouts) && (
      <Paper sx={{ p: 1 }}>{cutouts}</Paper>
    ),
    surveys: (
      <>
        <Paper>
          <Typography
            className={classes.accordionHeading}
            sx={{ px: 2, pt: 1.5 }}
          >
            Surveys
          </Typography>
          <div style={{ padding: "0.5rem 1rem 1rem" }}>
            <SurveyLinkList
              id={source.id}
              ra={source.ra}
              dec={source.dec}
              solarSystem={isSolarSystem}
              mpcName={source.mpc_name}
            />
          </div>
        </Paper>
        {!isReadOnly && teamFeatures.includes("observation_log") && (
          <ObservationLogPanel key={`log-${source.id}`} sourceId={source.id} />
        )}
        <SourcePapers objID={source.id} />
      </>
    ),
    photometry: (
      <Accordion
        key={`photometry-${viewKey}`}
        defaultExpanded={!view.collapsed.has("photometry")}
        disableGutters
        className={classes.flexColumn}
      >
        <AccordionSummary
          component="div"
          expandIcon={<ExpandMoreIcon />}
          aria-controls="photometry-content"
          sx={softButtonsSx}
          id="photometry-header"
          className={classes.accordionSummary}
          style={{ justifyContent: "space-between" }}
        >
          <div
            className={classes.flexRow}
            style={{
              alignItems: "center",
              justifyContent: "space-between",
              gap: "0.5rem",
              width: "100%",
              marginRight: "0.5rem",
            }}
          >
            <Typography className={classes.accordionHeading}>
              Photometry
            </Typography>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                flexDirection: "row",
                gap: "0.5rem",
              }}
            >
              <DisplayPhotStats photstats={source.photstats[0]} />
              {(!isGuided || view.presetId === "sed") && (
                <>
                  <PhotometryMagsys magsys={magsys} setMagsys={setMagsys} />
                  {!isSolarSystem && (
                    <div
                      style={{
                        display: "flex",
                        gap: "0.25rem",
                        alignItems: "center",
                      }}
                    >
                      <Tooltip
                        title={`On click, correct photometry for extinction, using G23 extinction law with Rv=3.1 (currently ${
                          showExtinctionCorrection ? "" : "NOT"
                        } corrected)`}
                      >
                        <div className={classes.switchContainer}>
                          <Button
                            primary={showExtinctionCorrection}
                            secondary={!showExtinctionCorrection}
                            size="small"
                            sx={{ height: "1.75rem" }}
                            onClick={(e: any) => {
                              e.stopPropagation();
                              setShowExtinctionCorrection(
                                !showExtinctionCorrection,
                              );
                            }}
                          >
                            Extinction
                          </Button>
                        </div>
                      </Tooltip>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </AccordionSummary>
        <AccordionDetails className={classes.accordionPlot}>
          <Grid container id="photometry-container">
            <div className={classes.plotContainer}>
              {!hasAnyPhotometry && <EmptyText>No photometry yet.</EmptyText>}
              {hasAnyPhotometry && (
                <PhotometryPlot
                  obj_id={source.id}
                  dm={source.dm}
                  annotations={source?.annotations || []}
                  spectra={plottedSpectra}
                  gcn_events={source.gcn_crossmatch || []}
                  duplicates={source.duplicates || []}
                  associated_objs={source.associated_objs || []}
                  magsys={magsys}
                  plotStyle={{
                    height: rightPanelVisible ? "65vh" : "75vh",
                  }}
                  mode={downMd ? "mobile" : "desktop"}
                  t0={source.t0 ?? annotatedT0}
                  axes={plotAxes}
                  showExtinctionCorrection={
                    showExtinctionCorrection && !isSolarSystem
                  }
                  is_roid={source.is_roid}
                  showSed={!isSolarSystem}
                  defaultTab={view.defaultPhotometryTab}
                  guided={isGuided}
                  xrayDatasets={xrayDatasets}
                  hasOpticalPhotometry={hasPhotometry}
                />
              )}
            </div>
            <Box className={classes.buttonContainer} sx={softButtonsSx}>
              <Button
                secondary
                onClick={() => {
                  setShowPhotometry(true);
                }}
                data-testid="show-photometry-table-button"
                disabled={!hasPhotometry}
              >
                Photometry Table
              </Button>
              {!isReadOnly && !isGuided && (
                <Link to={`/share_data/${source.id}`} role="link">
                  <Button secondary data-testid="tour-source-share">
                    Share data
                  </Button>
                </Link>
              )}
              {!isReadOnly && (
                <Link to={`/upload_photometry/${source.id}`} role="link">
                  <Button secondary data-testid="tour-source-upload">
                    Upload photometry
                  </Button>
                </Link>
              )}
              {showXrayUpload && !isGuided && (
                <Button
                  secondary
                  data-testid="upload-xray-photometry-button"
                  onClick={() => setXrayUploadOpen(true)}
                >
                  Upload X-ray photometry
                </Button>
              )}
              {hasPhotometry &&
                (!isGuided || view.presetId === "variables") && (
                  <Link to={`/source/${source.id}/periodogram`} role="link">
                    <Button secondary>Periodogram Analysis</Button>
                  </Link>
                )}
              <Button
                secondary
                onClick={() => setShowNotebook(true)}
                data-testid="open-notebook-dialog"
              >
                Download notebook
              </Button>
            </Box>
            <SourceNotebookDialog
              objId={source.id}
              open={showNotebook}
              onClose={() => setShowNotebook(false)}
            />
            {showXrayUpload && xrayUploadOpen && (
              <XrayUploadDialog
                sourceId={source.id}
                onClose={() => setXrayUploadOpen(false)}
              />
            )}
          </Grid>
        </AccordionDetails>
      </Accordion>
    ),
    epoch_astrometry:
      epochAstrometry.length > 0 ? (
        <Suspense fallback={<CircularProgress size={24} />}>
          <EpochAstrometryPanel key={source.id} series={epochAstrometry} />
        </Suspense>
      ) : null,
    spectroscopy: (
      <Accordion
        key={`spectroscopy-${viewKey}`}
        defaultExpanded={!view.collapsed.has("spectroscopy")}
        disableGutters
        className={classes.flexColumn}
      >
        <AccordionSummary
          expandIcon={<ExpandMoreIcon />}
          aria-controls="spectroscopy-content"
          id="spectroscopy-header"
        >
          <Typography className={classes.accordionHeading}>
            Spectroscopy
          </Typography>
        </AccordionSummary>
        <AccordionDetails className={classes.accordionPlot}>
          <Grid container id="spectroscopy-container">
            <div className={classes.plotContainer}>
              {spectra
                ?.filter((spectrum: any) => spectrum.pointing_offset)
                .map((spectrum: any) => (
                  <Alert key={spectrum.id} severity="warning" sx={{ mb: 1 }}>
                    The {spectrum.instrument_name} spectrum of{" "}
                    {spectrum.observed_at.slice(0, 10)} was taken{" "}
                    {spectrum.pointing_offset.toFixed(1)}° away from this
                    source. It may show another object.
                  </Alert>
                ))}
              {plottedSpectra.length === 0 &&
                waitingForSpectra &&
                (source.spectrum_exists ? (
                  <SpectraPlotSkeleton
                    height={rightPanelVisible ? "55vh" : "70vh"}
                  />
                ) : (
                  <CircularProgress color="secondary" />
                ))}
              {plottedSpectra.length === 0 &&
                !waitingForSpectra &&
                unsharedSpectraCount === 0 && (
                  <EmptyText>
                    {failedSpectra || associatedSpectra.isError
                      ? "Could not load spectra."
                      : "No spectrum yet."}
                  </EmptyText>
                )}
              {plottedSpectra.length > 0 && (
                <Suspense
                  fallback={
                    <div>
                      <CircularProgress color="secondary" />
                    </div>
                  }
                >
                  <SpectraPlot
                    spectra={plottedSpectra}
                    sourceId={source.id}
                    redshift={spectraRedshift}
                    plotStyle={{
                      height: rightPanelVisible ? "55vh" : "70vh",
                    }}
                    mode={downMd ? "mobile" : "desktop"}
                  />
                </Suspense>
              )}
              {!isReadOnly && <UnsharedSpectra sourceID={source.id} />}
            </div>
            <Box className={classes.buttonContainer} sx={softButtonsSx}>
              {!isReadOnly && !isGuided && (
                <Link to={`/share_data/${source.id}`} role="link">
                  <Button secondary>Share data</Button>
                </Link>
              )}
              {!isReadOnly && (
                <Link to={`/upload_spectrum/${source.id}`} role="link">
                  <Button secondary>Upload spectroscopy</Button>
                </Link>
              )}
            </Box>
          </Grid>
        </AccordionDetails>
      </Accordion>
    ),
    followup: (
      <Accordion
        expanded={followupExpanded}
        onChange={(_event, expanded) => setFollowupExpanded(expanded)}
        disableGutters
        className={`${classes.flexColumn} ${classes.emptyBand}`}
        data-testid="tour-source-followup"
      >
        <AccordionSummary
          expandIcon={<ExpandMoreIcon />}
          aria-controls="followup-content"
          id="followup-header"
        >
          <Typography className={classes.accordionHeading}>
            Follow-up
          </Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Box
            sx={{
              display: "flex",
              flexDirection: "column",
              gap: 2,
              overflow: "hidden",
            }}
          >
            {!isReadOnly && (
              <FollowupRequestForm
                obj_id={source.id}
                instrumentList={instrumentList}
                instrumentFormParams={instrumentFormParams}
                vlaRubinAlert={source.vla_rubin_alert}
                associatedRequests={source.associated_followup_requests}
                awaiting={awaiting}
                {...({ action: "createNew" } as any)}
              />
            )}
            <FollowupRequestLists
              followupRequests={source.followup_requests}
              associatedRequests={source.associated_followup_requests}
              instrumentList={instrumentList}
              instrumentFormParams={instrumentFormParams}
              showEmptyMessage={isReadOnly}
            />
          </Box>
        </AccordionDetails>
      </Accordion>
    ),
    forced_photometry: (
      <Accordion
        key={`forced_photometry-${viewKey}`}
        defaultExpanded={!view.collapsed.has("forced_photometry")}
        disableGutters
        className={`${classes.flexColumn} ${classes.emptyBand}`}
      >
        <AccordionSummary
          expandIcon={<ExpandMoreIcon />}
          aria-controls="followup-content"
          id="forced-photometry-header"
        >
          <Typography className={classes.accordionHeading}>
            Forced Photometry
          </Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Box
            sx={{
              display: "flex",
              flexDirection: "column",
              gap: 2,
              overflow: "hidden",
            }}
          >
            {!isReadOnly && (
              <FollowupRequestForm
                obj_id={source.id}
                instrumentList={instrumentList}
                instrumentFormParams={instrumentFormParams}
                requestType="forced_photometry"
                {...({ action: "createNew" } as any)}
              />
            )}
            <FollowupRequestLists
              followupRequests={source.followup_requests}
              instrumentList={instrumentList}
              instrumentFormParams={instrumentFormParams}
              requestType="forced_photometry"
              showEmptyMessage={isReadOnly}
            />
          </Box>
        </AccordionDetails>
      </Accordion>
    ),
    observing_run: (
      <Accordion
        key={`observing_run-${viewKey}`}
        defaultExpanded={!view.collapsed.has("observing_run")}
        disableGutters
        className={`${classes.flexColumn} ${classes.emptyBand}`}
      >
        <AccordionSummary
          expandIcon={<ExpandMoreIcon />}
          aria-controls="followup-content"
          id="observing-run-header"
        >
          <Typography className={classes.accordionHeading}>
            Assign Target to Observing Run
          </Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Box
            sx={{
              display: "flex",
              flexDirection: "column",
              gap: 2,
              overflow: "hidden",
            }}
          >
            {!isReadOnly && (
              <AssignmentForm
                obj_id={source.id}
                observingRunList={observingRunList}
                associatedAssignments={source.associated_assignments}
                awaiting={awaiting}
              />
            )}
            <AssignmentList
              assignments={source.assignments}
              associatedAssignments={source.associated_assignments}
              showEmptyMessage={isReadOnly}
            />
          </Box>
        </AccordionDetails>
      </Accordion>
    ),
    analysis: (
      <>
        <Accordion
          key={`analysis-${viewKey}`}
          defaultExpanded={!view.collapsed.has("analysis")}
          disableGutters
          className={classes.flexColumn}
        >
          <AccordionSummary
            component="div"
            expandIcon={<ExpandMoreIcon />}
            aria-controls="analysis-content"
            sx={softButtonsSx}
            id="analysis-header"
          >
            <Typography className={classes.accordionHeading}>
              External Analysis
            </Typography>
            {!isReadOnly && (
              <Button
                secondary
                size="small"
                data-testid="new-analysis-button"
                className={classes.headerButton}
                onClick={(e: any) => {
                  e.stopPropagation();
                  setAnalysisDialogOpen(true);
                }}
              >
                Add
              </Button>
            )}
          </AccordionSummary>
          <AccordionDetails
            className={classes.nestedTable}
            sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}
          >
            <AnalysisSummaryCards obj_id={source.id} />
            <AnalysisList obj_id={source.id} />
          </AccordionDetails>
        </Accordion>
        {!isReadOnly && (
          <Dialog
            open={analysisDialogOpen}
            onClose={() => setAnalysisDialogOpen(false)}
            maxWidth="md"
            fullWidth
          >
            <DialogTitle>New analysis</DialogTitle>
            <DialogContent>
              <div style={{ paddingTop: 8 }}>
                <AnalysisForm
                  obj_id={source.id}
                  onStarted={() => setAnalysisDialogOpen(false)}
                />
              </div>
            </DialogContent>
          </Dialog>
        )}
      </>
    ),
  };

  return (
    <Grid container spacing={1.5}>
      {showSourceViews && (
        <Grid size={12}>
          <SourceViewBar
            view={view}
            onSelectPreset={handleSelectPreset}
            onSelectUiMode={setUiMode}
          />
        </Grid>
      )}
      <Grid
        container
        size={{ xs: 12, lg: rightPanelVisible && !downLg ? 7 : 12 }}
        spacing={1.5}
        sx={{ alignContent: "flex-start" }}
      >
        <Grid
          size={12}
          sx={{
            order: 1,
          }}
        >
          <Paper style={{ padding: "0.5rem" }}>
            <div className={classes.container}>
              <div className={classes.header}>
                {!isReadOnly && <FavoritesButton sourceID={source.id} />}
                <h6 className={classes.name}>{source.id}</h6>
                <SourceAcknowledgment obj_id={source.id} />
                <div className={classes.sourceCandidates}>
                  <SourceCandidatesHistory
                    candidates={source?.candidates || []}
                  />
                </div>
                {!isReadOnly && (
                  <Box sx={{ ml: 1 }}>
                    <ObjectTags source={source} />
                  </Box>
                )}
              </div>
              <div className={classes.container}>
                <Tooltip title={showSourceViews ? "Hide views" : "Show views"}>
                  <IconButton
                    onClick={() => setShowSourceViews(!showSourceViews)}
                    size="small"
                  >
                    <DisplaySettingsIcon />
                  </IconButton>
                </Tooltip>
                {!downLg && (
                  <Tooltip
                    title={
                      rightPanelVisible ? "Hide side panel" : "Show side panel"
                    }
                  >
                    <IconButton
                      onClick={() => setRightPanelVisible(!rightPanelVisible)}
                      size="small"
                    >
                      {rightPanelVisible ? (
                        <KeyboardArrowRightIcon />
                      ) : (
                        <KeyboardArrowLeftIcon />
                      )}
                    </IconButton>
                  </Tooltip>
                )}
              </div>
            </div>
            {source.classifications?.length > 0 && (
              <Box sx={{ mb: 0.5 }}>
                <ShowClassification
                  classifications={source.classifications}
                  objId={source.id}
                  taxonomyList={taxonomyList}
                  shortened
                />
              </Box>
            )}
            <SourceCoordinates
              source={sourceWithPosition}
              showExtinction={!isSolarSystem}
            />
            <Box
              sx={{
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                columnGap: 1,
                "& > div": {
                  display: "flex",
                  alignItems: "center",
                  minHeight: 32,
                },
                "& > div:empty": { display: "none" },
              }}
            >
              {/* Meaningless for a solar-system object or in Solar System view. */}
              {!view.hideExtragalacticHeader &&
                (!isVariables || source.redshift != null) && (
                  <div>
                    <FieldLabel>Redshift</FieldLabel>
                    <SourceRedshift source={source} readOnly={isReadOnly} />
                  </div>
                )}
              <div className={classes.dmdlInfo}>
                {!view.hideExtragalacticHeader && source.dm && (
                  <div>
                    <FieldLabel>DM</FieldLabel>
                    {source.dm.toFixed(3)} mag
                  </div>
                )}
                {!view.hideExtragalacticHeader &&
                  source.luminosity_distance && (
                    <div>
                      <FieldLabel>
                        <i>D</i>
                        <sub>L</sub>
                      </FieldLabel>
                      {source.luminosity_distance.toFixed(2)} Mpc
                    </div>
                  )}
                {((!isGuided && !isSolarSystem) ||
                  source.t0 != null ||
                  annotatedT0 != null) && (
                  <div>
                    <FieldLabel>T0</FieldLabel>
                    <UpdateSourceT0
                      source={source}
                      annotatedT0={annotatedT0}
                      readOnly={isReadOnly}
                    />
                  </div>
                )}
              </div>
              {einsteinTime != null && (
                <div>
                  <FieldLabel>Einstein timescale</FieldLabel>
                  {Number(einsteinTime.toFixed(3))} days
                </div>
              )}
              <div>
                <FieldLabel>Aliases</FieldLabel>
                <SourceAlias source={source} readOnly={isReadOnly} />
              </div>
            </Box>
            <Box
              sx={{
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                columnGap: 2,
              }}
            >
              {!view.hideExtragalacticHeader && (
                <Box
                  className={classes.rowInfo}
                  data-testid="tour-source-tns"
                  sx={{ position: "relative" }}
                >
                  <FieldLabel>TNS</FieldLabel>
                  <SourceTNSAssociation
                    sourceId={source.id}
                    name={source.tns_name}
                    info={source.tns_info}
                    tnsRequest={source.tns_request}
                    readOnly={isReadOnly}
                  />
                </Box>
              )}
              {(source.mpc_name ||
                isSolarSystem ||
                view.presetId === "transients") && (
                <Box className={classes.rowInfo} sx={{ position: "relative" }}>
                  <FieldLabel>MPC</FieldLabel>
                  <SourceMPCAssociation
                    sourceId={source.id}
                    name={source.mpc_name}
                    firstDetected={source.first_detected}
                    readOnly={isReadOnly}
                  />
                </Box>
              )}
              {trackId != null && trackBrokerId != null && (
                <Box sx={{ pt: 0.5 }}>
                  <TrackCandidateSummary
                    trackId={String(trackId)}
                    brokerId={trackBrokerId}
                    objId={source.id}
                    survey={surveyOf(source)}
                    label={<FieldLabel sx={{ mr: 0.25 }}>Track</FieldLabel>}
                  />
                </Box>
              )}
              {!view.hideExtragalacticHeader &&
                ((!isGuided && !isVariables) ||
                  source.gcn_crossmatch?.length > 0) && (
                  <Box
                    className={classes.rowInfo}
                    sx={{ position: "relative" }}
                  >
                    <Tooltip title="Events this object was matched to by the GCN crossmatch or by hand">
                      <FieldLabel>GCN matches</FieldLabel>
                    </Tooltip>
                    {source.gcn_crossmatch?.length > 0 ? (
                      <SourceGCNCrossmatchList
                        gcn_crossmatches={gcn_crossmatches}
                        source={source}
                        matchedLocalizations={Object.fromEntries(
                          (source.gcn_crossmatch || []).map((gcn: any) => [
                            gcn.dateobs.replace(" ", "T"),
                            gcn.matched_localization_name,
                          ]),
                        )}
                      />
                    ) : (
                      <Chip
                        size="small"
                        variant="outlined"
                        label="None"
                        sx={emptyChipSx}
                      />
                    )}
                    {!isReadOnly && (
                      <HoverAction>
                        <UpdateSourceGCNCrossmatch source={source} />
                      </HoverAction>
                    )}
                  </Box>
                )}
            </Box>
            <SourceOrigin source={source} readOnly={isReadOnly} />
            {isExpert && source.groups?.length > 0 && (
              <AllocationTriggers
                key={source.id}
                sourceId={source.id}
                followupRequests={source.followup_requests}
                assignments={source.assignments}
                spectra={spectra ?? []}
                onShowFollowup={() => setFollowupExpanded(true)}
                readOnly={isReadOnly}
                showPassed
                showTitle
              />
            )}
            {!view.hideExtragalacticHeader && (!isVariables || source.host) && (
              <SourceHost
                source={source}
                brokerHosts={brokerHosts}
                brokerName={hostBroker?.name}
                isReadOnly={isReadOnly}
              />
            )}
            {sourceDuplicatesWithoutAssociatedObjs.length > 0 && (
              <LinkedObjsRow label="Possible duplicate of">
                {sourceDuplicatesWithoutAssociatedObjs.map((duplicate: any) => (
                  <LinkedObjChip
                    key={duplicate.obj_id}
                    obj={duplicate}
                    testId="duplicate-obj"
                    action={
                      !isReadOnly && (
                        <>
                          <Button
                            size="small"
                            variant="outlined"
                            color="inherit"
                            name={`confirmDuplicateButton${duplicate.obj_id}`}
                            onClick={() =>
                              confirmSourceDuplicate({
                                id: source.id,
                                duplicateId: duplicate.obj_id,
                              })
                            }
                            sx={{ textTransform: "none", py: 0 }}
                          >
                            Confirm same object
                          </Button>
                          <Button
                            size="small"
                            variant="outlined"
                            color="inherit"
                            name={`copySourceButton${duplicate.obj_id}`}
                            onClick={() =>
                              setCopyPhotometryDuplicate(duplicate)
                            }
                            sx={{ textTransform: "none", py: 0 }}
                          >
                            Copy photometry here
                          </Button>
                        </>
                      )
                    }
                  />
                ))}
              </LinkedObjsRow>
            )}
            {copyPhotometryDuplicate && (
              <CopyPhotometryDialog
                source={source}
                duplicate={copyPhotometryDuplicate}
                dialogOpen
                closeDialog={() => setCopyPhotometryDuplicate(null)}
              />
            )}
            {source?.associated_objs?.length > 0 && (
              <LinkedObjsRow label="Associated">
                <AssociatedObjs objs={source.associated_objs} />
              </LinkedObjsRow>
            )}
            {source.summary_history?.length > 0 &&
            currentUser?.preferences?.["showSimilarSources"] === true ? (
              <SimilarSources source={source} k={3} />
            ) : null}
            <Box
              sx={(theme) => {
                const { success, primary, secondary } = theme.palette;
                const dark = theme.palette.mode === "dark";
                const tint = (color: string) => ({
                  bgcolor: alpha(color, 0.14),
                  color: "text.primary",
                  "& .MuiButton-endIcon": { color },
                  "&:hover": { bgcolor: alpha(color, 0.22) },
                });
                return {
                  ...softButtonsSx(theme),
                  flexBasis: "100%",
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  gap: 0.75,
                  mt: 0.75,
                  "& [data-testid=interested-button].MuiButton-colorSuccess": {
                    bgcolor: alpha(success.main, 0.16),
                    color: "text.primary",
                    "&:hover": { bgcolor: alpha(success.main, 0.24) },
                  },
                  "& [data-testid=finding-chart-button], & [data-testid=observability-button], & [data-testid=observing-button]":
                    tint(dark ? secondary.main : primary.main),
                  "& [data-testid=send-to-button]": tint(
                    dark ? deepPurple[200] : deepPurple[500],
                  ),
                  "& [data-testid=search-alerts-button]": tint(
                    dark ? teal[200] : teal[700],
                  ),
                };
              }}
            >
              <Button
                secondary
                color="primary"
                size="small"
                component={Link}
                to={`/source/${source.id}/finder`}
                target="_blank"
                data-testid="finding-chart-button"
              >
                Finding chart
              </Button>
              <Button
                secondary
                color="primary"
                size="small"
                component={Link}
                to={`/observability/${source.id}`}
                target="_blank"
                data-testid="observability-button"
              >
                Observability
              </Button>
              {!isGuided && (
                <>
                  <Button
                    secondary
                    color="primary"
                    size="small"
                    endIcon={<ExpandMoreIcon />}
                    data-testid="observing-button"
                    aria-haspopup="true"
                    aria-expanded={Boolean(anchorElObserving)}
                    onClick={(e: any) => setAnchorElObserving(e.currentTarget)}
                  >
                    Observing
                  </Button>
                  <Menu
                    transitionDuration={50}
                    anchorEl={anchorElObserving}
                    open={Boolean(anchorElObserving)}
                    onClose={() => setAnchorElObserving(null)}
                    slotProps={{ list: { dense: true } }}
                  >
                    <MenuItem
                      component="a"
                      href={`/api/sources/${source.id}/finder`}
                      download="finder-chart"
                      onClick={() => setAnchorElObserving(null)}
                    >
                      <ListItemIcon>
                        <PictureAsPdfOutlinedIcon fontSize="small" />
                      </ListItemIcon>
                      Finding chart PDF
                    </MenuItem>
                    <MenuItem
                      component="a"
                      href={`/api/sources/${source.id}/observability`}
                      download={`observabilityChartRequest-${source.id}`}
                      data-testid={`observabilityChartRequest_${source.id}`}
                      onClick={() => setAnchorElObserving(null)}
                    >
                      <ListItemIcon>
                        <PictureAsPdfOutlinedIcon fontSize="small" />
                      </ListItemIcon>
                      Observability PDF
                    </MenuItem>
                    <Divider />
                    <MenuItem
                      onClick={() => {
                        setShowStarList(!showStarList);
                        setAnchorElObserving(null);
                      }}
                    >
                      <ListItemIcon>
                        <FormatListBulletedOutlinedIcon fontSize="small" />
                      </ListItemIcon>
                      {showStarList ? "Hide starlist" : "Show starlist"}
                    </MenuItem>
                  </Menu>
                </>
              )}
              {!isReadOnly && !isGuided && (
                <>
                  <Button
                    secondary
                    color="primary"
                    size="small"
                    endIcon={<SendOutlinedIcon />}
                    data-testid="send-to-button"
                    onClick={() => setSendToDialogOpen(true)}
                  >
                    Send to
                  </Button>
                  <SharingServicesDialog
                    obj_id={source.id}
                    dialogOpen={sendToDialogOpen}
                    setDialogOpen={setSendToDialogOpen}
                    publicPage={
                      <SourcePublish
                        sourceId={source.id}
                        isElements={{
                          summary: source.summary_history?.length > 0,
                          photometry: source.photometry_exists,
                          spectroscopy: source.spectrum_exists,
                          classifications: source.classifications?.length > 0,
                        }}
                      />
                    }
                    report={
                      <ValencyPublish
                        sourceId={source.id}
                        sourceGroups={source.groups ?? []}
                      />
                    }
                  />
                </>
              )}
              {alertBroker ? (
                <Tooltip
                  title={`Alerts for this object in ${alertBroker.name}`}
                >
                  <Link
                    to={`/brokers/${alertBroker.id}?${new URLSearchParams(
                      designation
                        ? { designation: String(designation) }
                        : {
                            objectId: source.id,
                            ...(source.ra != null && source.dec != null
                              ? {
                                  ra: String(source.ra),
                                  dec: String(source.dec),
                                  radius: "3",
                                }
                              : {}),
                          },
                    )}`}
                    target="_blank"
                  >
                    <Button
                      secondary
                      color="primary"
                      size="small"
                      endIcon={<SearchIcon />}
                      data-testid="search-alerts-button"
                    >
                      Search alerts
                    </Button>
                  </Link>
                </Tooltip>
              ) : (
                <Tooltip title="No broker is set as the default for alert search">
                  <span>
                    <Button
                      secondary
                      size="small"
                      disabled
                      endIcon={<SearchIcon />}
                    >
                      Search alerts
                    </Button>
                  </span>
                </Tooltip>
              )}
              {currentUser?.preferences?.["hideSourceSummary"] === true && (
                <ShowSummaryHistory
                  summaries={source.summary_history || []}
                  obj_id={source.id}
                  button
                />
              )}
              {!isReadOnly && (
                <SourceInterests
                  sourceID={source.id}
                  onDiscuss={() => commentPanel.openChannel(INTERESTED_CHANNEL)}
                />
              )}
              {notebookEnabled && (
                <Button
                  secondary
                  size="small"
                  component={Link}
                  to={`/source/${source.id}/notebook`}
                  data-testid="notebook-button"
                >
                  Jupyter notebook
                </Button>
              )}
              {!isReadOnly && isExpert && (
                <RequestDataAccess sourceID={source.id} />
              )}
              {isExpert && !view.hideExtragalacticHeader && (
                <WithholdFromTNS source={source} readOnly={isReadOnly} />
              )}
            </Box>
            {showStarList && <StarList sourceId={source.id} />}
            {showSummary &&
              noSummary &&
              (!isReadOnly || source.summary_history?.length > 0) && (
                <Box
                  sx={{
                    mt: 0.75,
                    display: "flex",
                    alignItems: "center",
                    gap: 0.5,
                  }}
                >
                  {summaryActions(true)}
                </Box>
              )}
            {showSummary && !noSummary && (
              <Box
                sx={(theme) => ({
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 1,
                  mt: 0.75,
                  py: 1,
                  pl: 1.5,
                  pr: 0.5,
                  borderRadius: "8px",
                  bgcolor: alpha(theme.palette.text.primary, 0.035),
                })}
              >
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Box
                    sx={{
                      fontSize: "0.65rem",
                      fontWeight: 600,
                      letterSpacing: "0.06em",
                      textTransform: "uppercase",
                      color: "text.secondary",
                      mb: 0.25,
                    }}
                  >
                    Summary
                  </Box>
                  <Box
                    sx={{
                      "& p": { fontSize: "0.9rem", lineHeight: 1.5 },
                      "& > div > div": { p: 0 },
                    }}
                  >
                    <ShowSummaries
                      summaries={source.summary_history || []}
                      showAISummaries={showAISummaries}
                    />
                  </Box>
                </Box>
                <Box
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    flexShrink: 0,
                  }}
                >
                  {summaryActions()}
                </Box>
              </Box>
            )}
            <Box
              id="source-groups"
              sx={(theme) => ({
                ...softButtonsSx(theme),
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                gap: 0.75,
                py: 0.5,
                mt: 1,
              })}
            >
              <SavedGroupChips groups={source.groups ?? []} max={5} />
              {!isReadOnly && (
                <EditSourceGroups
                  source={{
                    id: source.id,
                    currentGroupIds: source.groups?.map((g: any) => g.id),
                  }}
                  groups={groups}
                />
              )}
              {!isReadOnly && (
                <QuickSaveButtons
                  sourceId={source.id}
                  alreadySavedGroups={source.groups?.map((g: any) => g.id)}
                />
              )}
              {isExpert && <SourceSaveHistory groups={source.groups} />}
            </Box>
            {!cutoutsBelow && cutouts}
          </Paper>
        </Grid>
        {view.leftOrder.map((sectionId, idx) => {
          const node = leftSectionNodes[sectionId];
          if (!node) return null;
          return (
            <Grid
              key={sectionId}
              size={12}
              sx={{
                order: (stacked && STACKED_ORDER[sectionId]) || (idx + 1) * 10,
              }}
            >
              {node}
            </Grid>
          );
        })}
        {stacked && rightPanelContent}
      </Grid>
      <Grid size={rightPanelVisible && !downLg ? 5 : 12}>
        <Grid container spacing={1.5} columns={{ xs: 6 }}>
          {!stacked && rightPanelContent}
        </Grid>
        <PhotometryTable
          obj_id={source.id}
          open={showPhotometry}
          onClose={closePhotometryTable}
          magsys={magsys}
          setMagsys={setMagsys}
          t0={source.t0 ?? annotatedT0}
        />
      </Grid>
    </Grid>
  );
};

interface SourceProps {
  route: any;
}

const Source = ({ route }: SourceProps) => {
  const {
    data: source,
    isError,
    error,
    isLoading,
    isSuccess,
  } = useGetSourceQuery(route.id);
  const [addSourceView] = useAddSourceViewMutation();

  useEffect(() => {
    if (isSuccess && source?.id !== undefined) {
      addSourceView(route.id);
    }
  }, [isSuccess, source?.id, route.id, addSourceView]);

  if (isError) return (error as any)?.error ?? "Error while loading source";
  // The name is known from the route, so the page keeps its shape while the
  // rest arrives instead of going blank behind a whole-page spinner.
  if (isLoading || !source) return <SourceSkeleton objId={route.id} />;
  if (source.id === undefined) return "Source not found";
  // eslint-disable-next-line react-hooks/immutability
  document.title = source.id;

  return <SourceContent key={source.id} source={source} />;
};

export default withRouter(Source);
