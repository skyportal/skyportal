import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent, ReactNode } from "react";
import type { Theme } from "@mui/material/styles";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import MuiLink from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import ArrowDownward from "@mui/icons-material/ArrowDownward";
import ArrowForwardIcon from "@mui/icons-material/ArrowForward";
import ArrowUpward from "@mui/icons-material/ArrowUpward";
import FilterAltOutlinedIcon from "@mui/icons-material/FilterAltOutlined";
import HelpOutlineIcon from "@mui/icons-material/HelpOutlineOutlined";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import SortIcon from "@mui/icons-material/Sort";
import { Link, useSearchParams } from "react-router-dom";
import { ViewportList } from "react-viewport-list";

import { showNotification } from "baselayer/components/Notifications";
import {
  useGetProfileQuery,
  useIsReadOnly,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  setCandidatesAnnotationSortOptions,
  useGetCandidatesQuery,
} from "../../ducks/candidate/candidates";
import { photometryMinimalApi } from "../../ducks/photometry_minimal";
import { useGetBrokerHostsQuery } from "../../ducks/brokers";
import type { BrokerHost } from "../../ducks/brokers";
import { useCommentPanel } from "../../contexts/CommentPanelContext";
import { useAppDispatch, useAppSelector } from "../../types/hooks";
import type { Group } from "../../types";
import { dec_to_dms, ra_to_hours } from "../../units";
import { MAIN_CHANNEL } from "../comment/channels";
import ThumbnailList from "../thumbnail/ThumbnailList";
import EditSourceGroups from "../source/EditSourceGroups";
import type { FoundByEntry } from "../source/originUtils";
import SavedGroupChips from "../group/SavedGroupChips";
import SourceMPCAssociation from "../source/SourceMPCAssociation";
import SourceGCNCrossmatchList from "../source/SourceGCNCrossmatchList";
import DisplayPhotStats from "../source/DisplayPhotStats";
import { nedConeSearchUrl } from "../source/SurveyLinkList";
import ObjectTags from "../ObjectTags";
import RejectButton from "../RejectButton";
import VegaPhotometry from "../plot/VegaPhotometry";
import TrackCandidateSummary, {
  MPC_SURVEYS,
} from "../moving_object/TrackCandidateSummary";
import TrackBatch from "../moving_object/TrackBatch";
import type { SelectedTrack } from "../moving_object/TrackBatch";
import BrokerHostChip from "../broker/BrokerHostChip";
import Spinner from "../Spinner";
import ErrorBoundary from "../ErrorBoundary";
import Button from "../Button";
import SegmentedControl from "../SegmentedControl";
import SaveCandidateButton from "./SaveCandidateButton";
import FilterCandidateList, { hasUrlScanParams } from "./FilterCandidateList";
import ScanningPageCandidateAnnotations from "./ScanningPageCandidateAnnotations";
import AddClassificationsScanningPage from "./AddClassificationsScanningPage";
import CandidatePlugins from "./CandidatePlugins";
import CandidatesSkymap from "./CandidatesSkymap";
import MovingObjectCandidate from "./MovingObjectCandidate";
import { surveyOf } from "./candidateSurvey";
import GenerateReportForm from "./scan_reports/GenerateReportForm";
import { gcnNumberFields, scanViewOptions } from "./scanFormFields";
import type { ScanView } from "./scanFormFields";

const CommentThread = lazy(() => import("../comment/CommentThread"));

const numPerPage = 50;
const appBarHeight = { xs: 56, sm: 64 };

const mostRecentClass = (classifications: any[]) =>
  classifications
    .filter((c) => c.probability > 0)
    .sort((a, b) => (a.modified < b.modified ? 1 : -1))[0]?.classification;

const trackIdFor = (obj: any): string | null => {
  for (const annotation of obj.annotations) {
    const found = annotation.data?.track_id ?? annotation.data?.track?.id;
    if (found) return String(found);
  }
  return null;
};

const batchTrack = (candidate: any): SelectedTrack | null => {
  const trackId = trackIdFor(candidate);
  const survey = surveyOf(candidate) ?? "ZTF";
  if (!trackId || candidate.broker_id == null || !MPC_SURVEYS.includes(survey))
    return null;
  return {
    trackId,
    brokerId: candidate.broker_id,
    objId: candidate.id,
    survey,
  };
};

const groupStacks = (candidates: any[]) => {
  const stacks = new Map<string, any[]>();
  for (const candidate of candidates) {
    const key = candidate.stack_id ?? candidate.id;
    stacks.set(key, [...(stacks.get(key) ?? []), candidate]);
  }
  return [...stacks.values()];
};

const stackShadow = (theme: Theme, size: number) =>
  Array.from({ length: Math.min(size - 1, 2) }, (_, i) => {
    const offset = 6 * (i + 1);
    return `${offset}px ${offset}px 0 -2px ${theme.palette.background.paper}, ${offset}px ${offset}px 0 0 ${theme.palette.divider}`;
  }).join(", ");

const InfoRow = ({
  label,
  tooltip,
  children,
}: {
  label: string;
  tooltip?: string;
  children: ReactNode;
}) => (
  <Box
    sx={{
      display: "flex",
      flexWrap: "wrap",
      alignItems: "center",
      gap: 0.5,
    }}
  >
    <b>{label}</b>
    {tooltip && (
      <Tooltip title={tooltip}>
        <HelpOutlineIcon
          sx={{ fontSize: "0.8rem", color: "text.secondary", cursor: "help" }}
        />
      </Tooltip>
    )}
    {children}
  </Box>
);

interface CandidateTabsProps {
  candidate: any;
  filterGroups: Group[];
}

const CandidateTabs = ({ candidate, filterGroups }: CandidateTabsProps) => {
  const { scanningFirstTab = "comments", showBotComments } =
    (useGetProfileQuery().data?.preferences ?? {}) as any;
  const { setTarget, setOpen, setSpace, setChannel } = useCommentPanel();
  const [chosenTab, setChosenTab] = useState<string | null>(null);
  const commentCount =
    candidate.comment_count -
    (showBotComments ? 0 : candidate.bot_comment_count);
  const tab =
    chosenTab ??
    (scanningFirstTab === "comments" && commentCount > 0
      ? "comments"
      : "annotations");

  const openCommentPanel = () => {
    setTarget({ type: "source", id: candidate.id, origin: "scanning" });
    setSpace("comments");
    setChannel(MAIN_CHANNEL);
    setOpen(true);
  };

  return (
    <Box
      sx={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          mb: 1,
          borderBottom: 1,
          borderColor: "divider",
        }}
      >
        <Tabs
          value={tab}
          onChange={(_event, value) => setChosenTab(value)}
          variant="fullWidth"
          sx={{
            flex: 1,
            minHeight: 0,
            "& .MuiTab-root": {
              minHeight: 0,
              minWidth: 0,
              px: 1,
              py: 0.75,
              fontSize: "0.8rem",
              fontWeight: "bold",
              textTransform: "none",
            },
          }}
        >
          <Tab
            value="annotations"
            label={`Annotations (${candidate.annotations.length})`}
            data-testid={`annotations-tab-${candidate.id}`}
          />
          <Tab
            value="comments"
            label={`Comments (${commentCount})`}
            data-testid={`comments-tab-${candidate.id}`}
          />
        </Tabs>
        {tab === "comments" && (
          <Tooltip title="Open in the side panel">
            <IconButton
              size="small"
              onClick={openCommentPanel}
              data-testid={`comment-candidate-${candidate.id}`}
            >
              <OpenInNewIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
      </Box>
      {tab === "comments" ? (
        <Box sx={{ flex: 1, position: "relative", minHeight: "14rem" }}>
          <Box
            sx={{
              position: "absolute",
              inset: 0,
              display: "flex",
              flexDirection: "column",
            }}
          >
            <Suspense fallback={<CircularProgress size={20} />}>
              <CommentThread
                objID={candidate.id}
                origin="scanning"
                isCandidate
                includeCommentsOnAllResourceTypes={false}
                compact
              />
            </Suspense>
          </Box>
        </Box>
      ) : candidate.annotations.length > 0 ? (
        <ScanningPageCandidateAnnotations
          annotations={candidate.annotations}
          filterGroups={filterGroups}
        />
      ) : (
        <Typography variant="body2" color="text.secondary">
          No annotations
        </Typography>
      )}
    </Box>
  );
};

const activeSearchFilterLabels = (
  searchParams: Record<string, any> | null,
  scanMode: ScanView,
) => {
  if (!searchParams) return [];
  const labels: string[] = [];
  if (scanMode === "moving") labels.push("moving objects view");
  if (searchParams["filterIDs"]?.length > 0) labels.push("specific filters");
  if (searchParams["savedStatus"] && searchParams["savedStatus"] !== "all")
    labels.push("saved status");
  if (searchParams["listNameReject"]) labels.push("hidden rejected candidates");
  if (searchParams["classifications"]?.length > 0)
    labels.push("classifications");
  if (searchParams["classificationsReject"]?.length > 0)
    labels.push("excluded classifications");
  if (
    (searchParams["minRedshift"] !== "" &&
      searchParams["minRedshift"] != null) ||
    (searchParams["maxRedshift"] !== "" && searchParams["maxRedshift"] != null)
  )
    labels.push("redshift range");
  if (searchParams["localizationDateobs"]) labels.push("GCN skymap");
  if (
    gcnNumberFields.some(
      ({ name }) => searchParams[name] !== "" && searchParams[name] != null,
    )
  )
    labels.push("GCN crossmatch cuts");
  if (searchParams["annotationFilterList"]) labels.push("annotation filter");
  return labels;
};

const filterLink = (credit: FoundByEntry) =>
  credit.filter_id != null
    ? {
        component: Link,
        to: `/filter/${credit.filter_id}`,
        target: "_blank",
        rel: "noopener noreferrer",
        clickable: true,
      }
    : {};

type CreditGroup = [FoundByEntry, ...FoundByEntry[]];

const BrokerCredit = ({ matches }: { matches: CreditGroup }) => {
  const [expanded, setExpanded] = useState(false);
  const { broker, url, broker_id } = matches[0];
  const filters = matches.filter((credit) => credit.filter);
  const single = filters.length === 1 ? filters[0] : null;

  let label = broker;
  let title = `Found by ${broker}`;
  let action = {};
  if (filters.length > 1) {
    label = `${broker} · ${filters.length} filters`;
    title = expanded ? "Hide filters" : `Show the ${broker} filters it passed`;
    action = { onClick: () => setExpanded(!expanded) };
  } else if (single) {
    label = `${broker} · ${single.filter}`;
    title = `Passed "${single.filter}" on ${broker}`;
    action = filterLink(single);
  } else if (broker_id != null) {
    action = {
      component: Link,
      to: `/brokers/${broker_id}`,
      target: "_blank",
      rel: "noopener noreferrer",
      clickable: true,
    };
  }

  return (
    <>
      <Tooltip title={title}>
        <Chip
          size="small"
          variant="outlined"
          color="primary"
          icon={<FilterAltOutlinedIcon />}
          label={label}
          {...action}
          {...(url && {
            deleteIcon: (
              <OpenInNewIcon sx={{ fontSize: "0.9rem !important" }} />
            ),
            onDelete: (event: MouseEvent) => {
              event.preventDefault();
              window.open(url, "_blank", "noopener,noreferrer");
            },
          })}
        />
      </Tooltip>
      {expanded &&
        filters.map((credit) => (
          <Chip
            key={credit.filter_id ?? credit.filter}
            size="small"
            variant="outlined"
            label={credit.filter}
            {...filterLink(credit)}
          />
        ))}
    </>
  );
};

const FoundBy = ({ credits }: { credits: FoundByEntry[] }) => {
  const byBroker = new Map<string, CreditGroup>();
  for (const credit of credits) {
    const key = `${credit.broker}|${credit.url ?? ""}`;
    const group = byBroker.get(key);
    if (group) group.push(credit);
    else byBroker.set(key, [credit]);
  }
  if (byBroker.size === 0) return null;

  return (
    <InfoRow label="Found by:">
      {[...byBroker].map(([key, matches]) => (
        <BrokerCredit key={key} matches={matches} />
      ))}
    </InfoRow>
  );
};

const CandidateLink = ({ candidate }: { candidate: any }) => (
  <MuiLink
    href={`/source/${candidate.id}`}
    target="_blank"
    rel="noreferrer"
    data-testid={candidate.id}
    sx={{
      fontWeight: "bold",
      fontSize: "1.05rem",
      "&:hover": {
        color: (theme) =>
          theme.palette.mode === "dark"
            ? theme.palette.primary.main
            : theme.palette.primary.dark,
      },
    }}
  >
    {candidate.id}
  </MuiLink>
);

interface CandidateInfoProps {
  candidate: any;
  stack: any[];
  onSelect: (id: string) => void;
  filterGroups: Group[];
  hosts: Record<string, BrokerHost> | null | undefined;
}

const CandidateInfo = ({
  candidate,
  stack,
  onSelect,
  filterGroups,
  hosts,
}: CandidateInfoProps) => {
  const isReadOnly = useIsReadOnly();
  const { data: groups } = useGetGroupsQuery();
  const savedGroupIds = candidate.saved_groups?.map((g: any) => g.id) ?? [];
  const unsaved = (list: Group[]) =>
    list.filter((g) => !savedGroupIds.includes(g.id));
  const unsavedUserGroups = unsaved(groups?.userAccessible ?? []);
  const humanClass = mostRecentClass(
    (candidate.classifications ?? []).filter((c: any) => !c.ml),
  );
  const mlClass = mostRecentClass(
    (candidate.classifications ?? []).filter((c: any) => c.ml),
  );
  const tnsClass = candidate.tns_info?.object_type?.name;
  const stackIds = stack.map((member) => member.id);
  const otherMatches = (candidate.associated_objs ?? []).filter(
    (a: any) => !stackIds.includes(a.obj_id),
  );
  const [lastDetectedDate, lastDetectedTime] = String(
    candidate.last_detected_at,
  )
    .slice(0, 19)
    .split("T");

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: 0.25,
        fontSize: "0.875rem",
      }}
    >
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 0.5,
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <CandidateLink candidate={candidate} />
          {stack.length > 1 && (
            <SegmentedControl
              size="small"
              value={candidate.id}
              onChange={onSelect}
              options={stack.map((member) => ({
                value: member.id,
                label: surveyOf(member) ?? member.id,
              }))}
            />
          )}
        </Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
          {!isReadOnly && unsavedUserGroups.length > 0 && (
            <Box data-testid="tour-candidate-save">
              <SaveCandidateButton
                candidate={candidate}
                userGroups={unsavedUserGroups}
                filterGroups={unsaved(filterGroups)}
              />
            </Box>
          )}
          <RejectButton objID={candidate.id} />
          {candidate.photstats?.[0] && (
            <DisplayPhotStats photstats={candidate.photstats[0]} />
          )}
        </Box>
      </Box>
      <ObjectTags source={{ ...candidate, groups: candidate.saved_groups }} />
      {candidate.is_source && (
        <InfoRow label="Saved groups:">
          <EditSourceGroups
            source={{ id: candidate.id, currentGroupIds: savedGroupIds }}
            groups={(groups?.all ?? []).filter((g) => !g["single_user_group"])}
            icon
          />
          <SavedGroupChips groups={candidate.saved_groups} max={3} />
        </InfoRow>
      )}
      {otherMatches.length > 0 && (
        <InfoRow label="Matches with:">
          {otherMatches.map((a: any) => (
            <a
              key={a.obj_id}
              href={`/source/${a.obj_id}`}
              target="_blank"
              rel="noopener noreferrer"
            >
              {a.obj_id}
            </a>
          ))}
        </InfoRow>
      )}
      {candidate.origin && (
        <InfoRow label="Origin:">
          <Chip
            size="small"
            variant="outlined"
            label={candidate.origin}
            data-testid="candidateOriginChip"
          />
        </InfoRow>
      )}
      <FoundBy key={candidate.id} credits={candidate.found_by ?? []} />
      {candidate.gcn_matches?.length > 0 && (
        <InfoRow
          label="GCN matches:"
          tooltip="Events this object was matched to by the GCN crossmatch or by hand"
        >
          <SourceGCNCrossmatchList
            gcn_crossmatches={candidate.gcn_matches.map((m: any) => m.dateobs)}
            source={candidate}
            matchedLocalizations={Object.fromEntries(
              candidate.gcn_matches.map((m: any) => [
                m.dateobs.replace(" ", "T"),
                m.localization_name,
              ]),
            )}
          />
        </InfoRow>
      )}
      {candidate.last_detected_at && (
        <InfoRow label="Last detected:">
          <span>
            {lastDetectedTime}&nbsp;&nbsp;{lastDetectedDate}
          </span>
        </InfoRow>
      )}
      {candidate.ra != null && candidate.dec != null && (
        <Box>
          <b>Coordinates:</b>
          <Box sx={{ fontWeight: "bold", fontSize: "105%" }}>
            {ra_to_hours(candidate.ra)} &nbsp;{dec_to_dms(candidate.dec)}
          </Box>
          <Box sx={{ display: "flex", flexWrap: "wrap", columnGap: 1 }}>
            <span>
              (&alpha;,&delta;= {candidate.ra.toFixed(3)}, &nbsp;
              {candidate.dec.toFixed(3)})
            </span>
            <span>
              (l,b= {candidate.gal_lon.toFixed(3)}, &nbsp;
              {candidate.gal_lat.toFixed(3)})
            </span>
          </Box>
        </Box>
      )}
      {candidate.ra != null && candidate.dec != null && (
        <InfoRow label="Host:">
          {hosts && <BrokerHostChip host={hosts[candidate.id]} />}
          <a
            href={nedConeSearchUrl(candidate.ra, candidate.dec)}
            target="_blank"
            rel="noopener noreferrer"
          >
            NED
          </a>
        </InfoRow>
      )}
      <InfoRow label="MPC:">
        <SourceMPCAssociation
          sourceId={candidate.id}
          name={candidate.mpc_name}
          firstDetected={candidate.last_detected_at}
          readOnly={isReadOnly}
        />
      </InfoRow>
      <CandidatePlugins candidate={candidate} />
      <Box
        data-testid="tour-candidate-classifications"
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: 0.5,
        }}
      >
        <b>Classification(s):</b>
        {humanClass && <Chip size="small" label={humanClass} color="primary" />}
        {mlClass && (
          <Tooltip title="classification from an ML classifier">
            <Chip size="small" label={`ML: ${mlClass}`} />
          </Tooltip>
        )}
        {tnsClass && (
          <Tooltip title={candidate.tns_name ?? "classification from TNS"}>
            <Chip size="small" label={`TNS: ${tnsClass}`} />
          </Tooltip>
        )}
        <AddClassificationsScanningPage obj_id={candidate.id} />
      </Box>
    </Box>
  );
};

interface CandidateProps {
  stack: any[];
  filterGroups: Group[];
  index: number;
  totalMatches: number;
  hosts: Record<string, BrokerHost> | null | undefined;
}

const photometryPlotStyle = {
  width: "92%",
  height: "100%",
  minHeight: "19.5rem",
  maxHeight: "19.5rem",
};

const Candidate = ({
  stack,
  filterGroups,
  index,
  totalMatches,
  hosts,
}: CandidateProps) => {
  const lead = stack[0];
  const [selectedId, setSelectedId] = useState<string>(lead.id);
  const candidate = stack.find((c) => c.id === selectedId) ?? lead;
  const trackId = trackIdFor(candidate);

  return (
    <Paper
      variant="outlined"
      data-testid={`candidate-${index}`}
      sx={{
        borderWidth: 2,
        mb: stack.length > 1 ? 3 : 2,
        boxShadow:
          stack.length > 1
            ? (theme: Theme) => stackShadow(theme, stack.length)
            : undefined,
        p: 1,
        display: "grid",
        rowGap: 1,
        justifyContent: "space-between",
        gridTemplateColumns: {
          xs: "100%",
          sm: "55% 45%",
          lg: "26% 22% 32% 20%",
        },
        gridTemplateAreas: {
          xs: `"info" "thumbnails" "photometry" "annotations"`,
          sm: `"thumbnails info" "photometry annotations"`,
          lg: `"thumbnails info photometry annotations"`,
        },
      }}
    >
      <Box sx={{ gridArea: "thumbnails" }}>
        <ThumbnailList
          ra={lead.ra}
          dec={lead.dec}
          thumbnails={lead.thumbnails}
          objID={lead.id}
          size="100%"
          minSize="6rem"
          maxSize="8.8rem"
          titleSize="0.7rem"
          useGrid={false}
          columns={3}
          noMargin
          footer={
            <Typography sx={{ fontWeight: "bold" }}>
              {`${index}/${totalMatches}`}
            </Typography>
          }
        />
      </Box>
      <Box sx={{ gridArea: "info", pl: 2 }}>
        <CandidateInfo
          candidate={candidate}
          stack={stack}
          onSelect={setSelectedId}
          filterGroups={filterGroups}
          hosts={hosts}
        />
      </Box>
      <Box sx={{ gridArea: "photometry" }}>
        <VegaPhotometry
          sourceId={lead.id}
          style={photometryPlotStyle}
          defaultShowUpperLimits={false}
          renderer="canvas"
        />
        {trackId && candidate.broker_id != null && (
          <TrackCandidateSummary
            trackId={trackId}
            brokerId={candidate.broker_id}
            objId={candidate.id}
            survey={surveyOf(candidate)}
          />
        )}
      </Box>
      <Box
        sx={{
          gridArea: "annotations",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          gap: 1,
          minHeight: "100%",
          pl: 0.5,
          overflowWrap: "break-word",
        }}
      >
        <CandidateTabs
          key={candidate.id}
          candidate={candidate}
          filterGroups={filterGroups}
        />
      </Box>
    </Paper>
  );
};

interface CandidateListProps {
  defaultGroupIDs?: number[] | undefined;
  embedded?: boolean | undefined;
}

const CandidateList = ({
  defaultGroupIDs,
  embedded = false,
}: CandidateListProps = {}) => {
  const dispatch = useAppDispatch();
  const [urlSearchParams, setUrlSearchParams] = useSearchParams();
  const hasInitialUrlScan = !embedded && hasUrlScanParams(urlSearchParams);
  const [scanMode, setScanMode] = useState<ScanView>(() =>
    !embedded && urlSearchParams.get("scanMode") === "moving"
      ? "moving"
      : "objects",
  );
  const [filterGroups, setFilterGroups] = useState<Group[]>([]);
  const [reportDialogOpen, setReportDialogOpen] = useState(false);
  const [selectedTracks, setSelectedTracks] = useState<
    Record<string, SelectedTrack>
  >({});
  const [searchParams, setSearchParams] = useState<Record<string, any> | null>(
    null,
  );
  const resultsRef = useRef<HTMLDivElement>(null);
  const sortOptions = useAppSelector(
    (state) => state.candidates.selectedAnnotationSortOptions,
  );
  const sortOrder = sortOptions?.order ?? null;
  const { data: userProfile } = useGetProfileQuery();
  const preferences = userProfile?.preferences as any;
  const defaultScanningProfile = preferences?.scanningProfiles?.find(
    (profile: any) => profile.default,
  );
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();

  const { data, isFetching } = useGetCandidatesQuery(
    scanMode === "moving"
      ? { ...searchParams, movingObjects: true }
      : (searchParams ?? {}),
    { skip: searchParams === null },
  );
  const {
    candidates = [],
    pageNumber = 1,
    totalMatches = 0,
    queryID = null,
  } = data ?? {};
  const pageCount = Math.max(1, Math.ceil(totalMatches / numPerPage));
  const stacks = useMemo(() => groupStacks(candidates), [candidates]);
  const candidateIds = useMemo(
    () => candidates.map((c: any) => c.id),
    [candidates],
  );
  const { data: hosts } = useGetBrokerHostsQuery(candidateIds, {
    skip: candidateIds.length === 0 || scanMode === "moving",
  });

  const hasDefaultGroups = Boolean(defaultGroupIDs?.length);
  const hydratedDefaultSort = useRef(hasDefaultGroups || hasInitialUrlScan);

  useEffect(() => {
    if (hydratedDefaultSort.current || !userProfile) return;
    hydratedDefaultSort.current = true;
    if (!defaultScanningProfile?.sortingOrder) return;
    dispatch(
      setCandidatesAnnotationSortOptions({
        origin: defaultScanningProfile.sortingOrigin,
        key: defaultScanningProfile.sortingKey,
        order: defaultScanningProfile.sortingOrder,
      }),
    );
  }, [dispatch, userProfile, defaultScanningProfile]);

  useEffect(() => {
    dispatch(photometryMinimalApi.util.invalidateTags(["Photometry"]));
  }, [pageNumber, dispatch]);

  useEffect(() => {
    const results = resultsRef.current;
    if (results && results.getBoundingClientRect().top < 0)
      results.scrollIntoView();
  }, [searchParams]);

  const updateUrlParams = (updater: (next: URLSearchParams) => void) => {
    if (embedded) return;
    setUrlSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        updater(next);
        return next;
      },
      { replace: true },
    );
  };

  const syncUrlParams = (next: URLSearchParams) => {
    if (embedded) return;
    setUrlSearchParams(next, { replace: true });
  };

  const changeScanMode = (mode: ScanView) => {
    if (mode === scanMode) return;
    setScanMode(mode);
    if (searchParams) {
      setSearchParams({ ...searchParams, pageNumber: 1, queryID: undefined });
      updateUrlParams((next) => {
        if (mode === "moving") next.set("scanMode", "moving");
        else next.delete("scanMode");
        next.delete("pageNumber");
      });
    }
  };

  const goToPage = (page: number) => {
    dispatch(showNotification("Loading more candidates..."));
    setSearchParams({ ...searchParams, pageNumber: page, numPerPage, queryID });
    updateUrlParams((next) => {
      if (page > 1) next.set("pageNumber", String(page));
      else next.delete("pageNumber");
    });
  };

  const sort = () => {
    const order =
      sortOrder === null ? "asc" : sortOrder === "asc" ? "desc" : null;
    dispatch(setCandidatesAnnotationSortOptions({ ...sortOptions, order }));
    setSearchParams({
      ...searchParams,
      pageNumber: 1,
      queryID: undefined,
      sortByAnnotationOrigin: order ? sortOptions.origin : null,
      sortByAnnotationKey: order ? sortOptions.key : null,
      sortByAnnotationOrder: order,
    });
    updateUrlParams((next) => {
      if (order) {
        next.set("sortingOrigin", sortOptions.origin);
        next.set("sortingKey", sortOptions.key);
        next.set("sortingOrder", order);
      } else {
        next.delete("sortingOrigin");
        next.delete("sortingKey");
        next.delete("sortingOrder");
      }
      next.delete("pageNumber");
    });
  };

  const activeFilters = activeSearchFilterLabels(searchParams, scanMode);

  const fullPageParams = new URLSearchParams();
  const activeGroupIDs = searchParams?.["groupIDs"]?.length
    ? searchParams["groupIDs"]
    : filterGroups.length > 0
      ? filterGroups.map((g) => g.id)
      : defaultGroupIDs;
  if (activeGroupIDs?.length) {
    fullPageParams.set("groupIDs", activeGroupIDs.join(","));
  }
  if (searchParams?.["filterIDs"]?.length) {
    fullPageParams.set("filterIDs", searchParams["filterIDs"].join(","));
  }
  const fullPageQuery = fullPageParams.toString();
  const fullPageUrl = fullPageQuery
    ? `/candidates?${fullPageQuery}`
    : "/candidates";

  return (
    <Box data-testid={embedded ? undefined : "tour-candidates-page"}>
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: 2,
          mb: embedded ? 1 : 1.5,
        }}
      >
        {!embedded && (
          <Typography variant="h5" sx={{ fontWeight: "bold" }}>
            Scan candidates
          </Typography>
        )}
        <Box sx={{ ml: "auto", display: "flex", flexWrap: "wrap", gap: 1 }}>
          {embedded && (
            <Tooltip title="Open in full Candidates page">
              <Button
                secondary
                size="small"
                component={Link}
                to={fullPageUrl}
                endIcon={<OpenInNewIcon />}
                data-testid="scanGroupCandidatesButton"
              >
                Open full page
              </Button>
            </Tooltip>
          )}
          <Tooltip title="Generate a report of saved candidates">
            <Button
              secondary
              size="small"
              onClick={() => setReportDialogOpen(true)}
            >
              Generate report
            </Button>
          </Tooltip>
          <Tooltip title="View previously generated scanning reports">
            <Button
              secondary
              size="small"
              component={Link}
              to="/candidates/scan_reports"
            >
              View reports
            </Button>
          </Tooltip>
        </Box>
        <GenerateReportForm
          dialogOpen={reportDialogOpen}
          setDialogOpen={setReportDialogOpen}
        />
      </Box>
      <Box data-testid={embedded ? undefined : "tour-candidates-filter"}>
        <FilterCandidateList
          setFilterGroups={setFilterGroups}
          numPerPage={numPerPage}
          setSearchParams={setSearchParams}
          scanView={scanMode}
          setScanView={setScanMode}
          syncUrlParams={syncUrlParams}
          defaultGroupIDs={defaultGroupIDs}
          embedded={embedded}
        />
        {searchParams ? (
          <Box ref={resultsRef} sx={{ mt: 1.5, scrollMarginTop: appBarHeight }}>
            <Paper
              variant="outlined"
              sx={{
                position: { xs: "static", sm: "sticky" },
                top: appBarHeight,
                zIndex: 3,
                mb: 2,
                px: 2,
                py: 0.5,
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 1,
              }}
            >
              <Box
                sx={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  gap: 2,
                }}
              >
                <Typography variant="h6">
                  {isFetching
                    ? "Searching..."
                    : `Found ${totalMatches} ${scanMode === "moving" ? "moving object" : "candidate"}${totalMatches === 1 ? "" : "s"}.`}
                </Typography>
                <SegmentedControl
                  size="small"
                  value={scanMode}
                  onChange={changeScanMode}
                  options={scanViewOptions}
                />
              </Box>
              <Box
                sx={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  gap: 1,
                }}
              >
                {scanMode === "moving" && (
                  <>
                    <Button
                      secondary
                      size="small"
                      onClick={() =>
                        setSelectedTracks((current) => ({
                          ...current,
                          ...Object.fromEntries(
                            candidates
                              .map(batchTrack)
                              .filter(
                                (t: SelectedTrack | null): t is SelectedTrack =>
                                  t !== null,
                              )
                              .map((t: SelectedTrack) => [t.trackId, t]),
                          ),
                        }))
                      }
                      disabled={isFetching}
                    >
                      Select page
                    </Button>
                    <TrackBatch
                      selected={Object.values(selectedTracks)}
                      onRemove={(trackId) =>
                        setSelectedTracks(({ [trackId]: _, ...rest }) => rest)
                      }
                      onClear={() => setSelectedTracks({})}
                    />
                  </>
                )}
                {scanMode === "objects" && (
                  <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                    <Typography variant="body2" color="text.secondary">
                      Cards open on
                    </Typography>
                    <Tooltip title="Comments only when the candidate has some">
                      <Box sx={{ display: "flex" }}>
                        <SegmentedControl
                          size="small"
                          value={preferences?.scanningFirstTab ?? "comments"}
                          onChange={(value) =>
                            updateUserPreferences({ scanningFirstTab: value })
                          }
                          options={[
                            { value: "annotations", label: "Annotations" },
                            { value: "comments", label: "Comments" },
                          ]}
                        />
                      </Box>
                    </Tooltip>
                  </Box>
                )}
                <Tooltip title="Sort on Selected Annotation">
                  <span>
                    <IconButton
                      onClick={sort}
                      disabled={!sortOptions || isFetching}
                      data-testid="sortOnAnnotationButton"
                      sx={{ "&:hover": { color: "primary.main" } }}
                    >
                      <SortIcon />
                      {sortOrder === "asc" && <ArrowUpward />}
                      {sortOrder === "desc" && <ArrowDownward />}
                    </IconButton>
                  </span>
                </Tooltip>
                <Button
                  primary
                  size="small"
                  onClick={() => goToPage(pageNumber - 1)}
                  disabled={pageNumber === 1 || isFetching}
                >
                  <ArrowBackIcon />
                  Previous
                </Button>
                <Typography variant="body2">
                  Page {pageNumber} of {pageCount}
                </Typography>
                <Button
                  primary
                  size="small"
                  onClick={() => goToPage(pageNumber + 1)}
                  disabled={pageNumber >= pageCount || isFetching}
                >
                  Next
                  <ArrowForwardIcon />
                </Button>
                {candidates.length > 0 && (
                  <Button
                    primary
                    size="small"
                    onClick={() => window.scrollTo({ top: 0 })}
                    sx={{ display: { xs: "none", sm: "inline-flex" } }}
                  >
                    Back to top <ArrowUpward />
                  </Button>
                )}
              </Box>
            </Paper>
            {searchParams["localizationDateobs"] &&
              searchParams["localizationName"] && (
                <CandidatesSkymap
                  dateobs={searchParams["localizationDateobs"]}
                  localizationName={searchParams["localizationName"]}
                  candidates={candidates}
                />
              )}
            {isFetching ? (
              <Spinner />
            ) : candidates.length === 0 ? (
              <Paper
                variant="outlined"
                sx={{
                  p: 4,
                  textAlign: "center",
                  bgcolor: (theme) =>
                    theme.palette.mode === "light"
                      ? "common.white"
                      : "background.paper",
                }}
              >
                <Typography variant="subtitle1" gutterBottom>
                  No {scanMode === "moving" ? "moving objects" : "candidates"}{" "}
                  matched your search.
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {activeFilters.length > 0
                    ? `Active filters (${activeFilters.join(", ")}) or the selected date range may be hiding results. Open "More filters" to review or reset them.`
                    : "Try expanding the date range or selecting additional groups."}
                </Typography>
              </Paper>
            ) : scanMode === "moving" ? (
              <ViewportList items={candidates}>
                {(candidate: any, index: number) => {
                  const track = batchTrack(candidate);
                  return (
                    <ErrorBoundary
                      key={candidate.id}
                      fallback={
                        <Typography color="error" sx={{ mb: 2 }}>
                          Could not display {candidate.id}.
                        </Typography>
                      }
                    >
                      <MovingObjectCandidate
                        candidate={candidate}
                        trackId={trackIdFor(candidate)}
                        filterGroups={filterGroups}
                        index={(pageNumber - 1) * numPerPage + index + 1}
                        totalMatches={totalMatches}
                        selected={Boolean(
                          track && selectedTracks[track.trackId],
                        )}
                        onToggleSelected={
                          track
                            ? () =>
                                setSelectedTracks(
                                  ({ [track.trackId]: was, ...rest }) =>
                                    was
                                      ? rest
                                      : { ...rest, [track.trackId]: track },
                                )
                            : undefined
                        }
                      />
                    </ErrorBoundary>
                  );
                }}
              </ViewportList>
            ) : (
              <ViewportList items={stacks}>
                {(stack: any[], index: number) => (
                  <ErrorBoundary
                    key={stack[0].id}
                    fallback={
                      <Typography color="error" sx={{ mb: 2 }}>
                        Could not display {stack[0].id}.
                      </Typography>
                    }
                  >
                    <Candidate
                      stack={stack}
                      filterGroups={filterGroups}
                      index={(pageNumber - 1) * numPerPage + index + 1}
                      totalMatches={totalMatches}
                      hosts={hosts}
                    />
                  </ErrorBoundary>
                )}
              </ViewportList>
            )}
          </Box>
        ) : (
          <Typography
            color="text.secondary"
            sx={{ mt: 4, textAlign: "center" }}
          >
            Select one or more groups, then click Search.
          </Typography>
        )}
      </Box>
    </Box>
  );
};

export default CandidateList;
