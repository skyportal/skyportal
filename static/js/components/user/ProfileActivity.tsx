import {
  Fragment,
  ReactNode,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link as RouterLink } from "react-router-dom";

import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";

import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import LocalFireDepartmentIcon from "@mui/icons-material/LocalFireDepartment";
import LocalFireDepartmentOutlinedIcon from "@mui/icons-material/LocalFireDepartmentOutlined";
import PublicIcon from "@mui/icons-material/Public";
import StarIcon from "@mui/icons-material/Star";
import StarBorderIcon from "@mui/icons-material/StarBorder";
import VisibilityIcon from "@mui/icons-material/Visibility";
import VisibilityOffIcon from "@mui/icons-material/VisibilityOff";
import VisibilityOffOutlinedIcon from "@mui/icons-material/VisibilityOffOutlined";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";

import Button from "../Button";
import Paper from "../Paper";
import {
  GcnCardBody,
  QuickStatsRibbon,
  RichMedia,
  buildNarrationText,
} from "../newsfeed/RichFeedMedia";
import UserAvatar, { getUserRealName } from "./UserAvatar";
import CutoutImage from "../thumbnail/CutoutImage";
import { isPlaceholder } from "../thumbnail/ThumbnailList";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import { useGetUserActivityInfiniteQuery } from "../../ducks/users";
import type {
  ActivityAuthor,
  ActivityItem,
  ActivityKind,
  ActivityObj,
  ActivitySavedGroup,
  PublicProfile,
} from "../../ducks/users";

dayjs.extend(relativeTime);
dayjs.extend(utc);

export const ACTIVITY_LABELS: [ActivityKind, string][] = [
  ["sources_saved", "Sources saved"],
  ["classifications", "Classifications"],
  ["comments", "Comments"],
  ["annotations", "Annotations"],
  ["spectra", "Spectra"],
  ["followup_requests", "Follow-up requests"],
];

const ACTIVITY_VERBS: Record<ActivityKind, string> = {
  sources_saved: "saved",
  classifications: "classified",
  comments: "commented on",
  annotations: "annotated",
  spectra: "uploaded a spectrum of",
  followup_requests: "requested follow-up of",
  gcn_events: "logged GCN event",
  gcn_extractions: "extracted Circex note for",
};

const TILE = {
  flex: "0 1 calc((100% - 12px) / 4)",
  minWidth: 0,
  maxWidth: 240,
  aspectRatio: "1",
  borderRadius: 1,
  display: "block",
  bgcolor: "action.hover",
};

interface ActivityGroup {
  newest: ActivityItem;
  items: ActivityItem[];
}

interface ActivityDay {
  day: string;
  groups: ActivityGroup[];
}

const localTime = (createdAt: string) => dayjs.utc(`${createdAt}Z`).local();

const authorKey = (item: ActivityItem) =>
  item.author ? String(item.author.id) : "";

const groupByDay = (items: ActivityItem[]) =>
  items.reduce<ActivityDay[]>((days, item) => {
    const day = localTime(item.created_at).format("YYYY-MM-DD");
    let current = days[days.length - 1];
    if (!current || current.day !== day) {
      current = { day, groups: [] };
      days.push(current);
    }
    const group = current.groups[current.groups.length - 1];
    if (
      group &&
      item.obj_id &&
      group.newest.obj_id === item.obj_id &&
      authorKey(group.newest) === authorKey(item)
    ) {
      group.items.push(item);
    } else {
      current.groups.push({ newest: item, items: [item] });
    }
    return days;
  }, []);

const dayLabel = (day: string) => {
  const date = dayjs(day);
  if (date.isSame(dayjs(), "day")) return "Today";
  if (date.isSame(dayjs().subtract(1, "day"), "day")) return "Yesterday";
  return date.format(
    date.isSame(dayjs(), "year") ? "dddd, MMMM D" : "MMMM D, YYYY",
  );
};

const joinVerbs = (items: ActivityItem[]) => {
  const kinds = [...new Set(items.map((item) => item.kind))].sort(
    (a, b) => Number(a === "sources_saved") - Number(b === "sources_saved"),
  );
  const verbs = kinds.map((kind) => ACTIVITY_VERBS[kind]);
  if (verbs.length === 1) return verbs[0];
  return `${verbs.slice(0, -1).join(", ")} and ${verbs[verbs.length - 1]}`;
};

const SavedTo = ({ groups }: { groups: ActivitySavedGroup[] }) => {
  const named = groups.slice(0, 2);
  const rest = groups.slice(2);
  return (
    <>
      {" to "}
      {named.map((group, index) => (
        <Fragment key={group.id}>
          {index > 0 && (rest.length ? ", " : " and ")}
          <Link
            component={RouterLink}
            to={`/group/${group.id}`}
            sx={{ fontWeight: 600 }}
          >
            {group.name}
          </Link>
        </Fragment>
      ))}
      {rest.length > 0 && (
        <>
          {" and "}
          <Tooltip title={rest.map((group) => group.name).join(", ")}>
            <Box component="span" sx={{ fontWeight: 600, cursor: "default" }}>
              {rest.length} more
            </Box>
          </Tooltip>
        </>
      )}
    </>
  );
};

interface LightCurveProps {
  points: [number, number, string][];
  colors: Record<string, string>;
}

const LightCurve = ({ points, colors }: LightCurveProps) => {
  const [today] = useState(() => Date.now() / 86400000 + 40587);
  const mjds = points.map(([mjd]) => mjd);
  const mags = points.map(([, mag]) => mag);
  const [x0, x1] = [Math.min(...mjds), Math.max(...mjds)];
  const [y0, y1] = [Math.min(...mags), Math.max(...mags)];
  const x = (mjd: number) =>
    x1 > x0 ? 20 + (74 * (mjd - x0)) / (x1 - x0) : 57;
  const y = (mag: number) => (y1 > y0 ? 8 + (70 * (mag - y0)) / (y1 - y0) : 43);
  const ago = (mjd: number) => Math.round(today - mjd).toLocaleString();

  return (
    <Box sx={{ ...TILE, color: "text.secondary" }}>
      <svg
        viewBox="0 0 100 100"
        width="100%"
        height="100%"
        style={{ display: "block" }}
      >
        {(y1 > y0 ? [y0, y1] : [y0]).map((mag) => (
          <line
            key={mag}
            x1={18}
            x2={97}
            y1={y(mag)}
            y2={y(mag)}
            stroke="currentColor"
            strokeOpacity={0.25}
            strokeWidth={0.5}
          />
        ))}
        <path
          d="M18 4 V82 H97"
          fill="none"
          stroke="currentColor"
          strokeOpacity={0.6}
          strokeWidth={0.6}
        />
        <g fill="currentColor" fontSize={5}>
          <text x={16} y={y(y0) + 1.8} textAnchor="end">
            {y0.toFixed(1)}
          </text>
          {y1 > y0 && (
            <text x={16} y={y(y1) + 1.8} textAnchor="end">
              {y1.toFixed(1)}
            </text>
          )}
          {ago(x0) === ago(x1) ? (
            <text x={57} y={88} textAnchor="middle">
              {ago(x0)}
            </text>
          ) : (
            <>
              <text x={18} y={88}>
                {ago(x0)}
              </text>
              <text x={97} y={88} textAnchor="end">
                {ago(x1)}
              </text>
            </>
          )}
        </g>
        <g fill="currentColor" fillOpacity={0.7} fontSize={4}>
          <text x={57} y={96} textAnchor="middle">
            days ago
          </text>
          <text x={4} y={43} textAnchor="middle" transform="rotate(-90 4 43)">
            mag
          </text>
        </g>
        {points.map(([mjd, mag, band], index) => (
          <circle
            key={index}
            cx={x(mjd)}
            cy={y(mag)}
            r={1.6}
            fill={colors[band] ?? "#888"}
          />
        ))}
      </svg>
    </Box>
  );
};

interface MediaProps {
  objId: string;
  obj: ActivityObj;
  colors: Record<string, string>;
}

const Media = ({ objId, obj, colors }: MediaProps) => {
  const [failed, setFailed] = useState<string[]>([]);
  const stamps = obj.thumbnails
    .filter(
      (t) => !isPlaceholder(t.public_url) && !failed.includes(t.public_url),
    )
    .slice(0, 3);
  const curve = obj.photometry.length > 1;
  if (!stamps.length && !curve) return null;

  return (
    <Link
      component={RouterLink}
      to={`/source/${objId}`}
      sx={{ display: "flex", gap: 0.5, mt: 1 }}
    >
      {stamps.map((t) => (
        <CutoutImage
          key={t.public_url}
          thumbnail={t}
          alt={`${objId} ${t.type}`}
          onFail={() => setFailed((urls) => [...urls, t.public_url])}
          sx={{ ...TILE, objectFit: "cover" }}
        />
      ))}
      {curve && <LightCurve points={obj.photometry} colors={colors} />}
    </Link>
  );
};

const Comments = ({ items }: { items: ActivityItem[] }) => (
  <Box
    sx={{
      display: "flex",
      flexDirection: "column",
      alignItems: "flex-start",
      gap: 0.75,
      mt: 1,
    }}
  >
    {items.map((item, index) => (
      <Box
        key={`${item.created_at}-${index}`}
        sx={{
          bgcolor: "action.hover",
          borderRadius: 3,
          px: 1.5,
          py: 0.75,
          maxWidth: "100%",
        }}
      >
        <Typography variant="body2" sx={{ overflowWrap: "anywhere" }}>
          {item.detail}
        </Typography>
      </Box>
    ))}
  </Box>
);

const Tags = ({ items }: { items: ActivityItem[] }) => {
  const tags = items.filter((item) => item.detail);
  if (!tags.length) return null;
  return (
    <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5, mt: 1 }}>
      {tags.map((item, index) => (
        <Chip
          key={`${item.kind}-${item.created_at}-${index}`}
          size="small"
          variant="outlined"
          label={item.detail}
        />
      ))}
    </Box>
  );
};

interface PostProps {
  author: ActivityAuthor | null;
  linkAuthor?: boolean;
  showMediaWithComments?: boolean;
  richMode?: boolean;
  reelsMode?: boolean;
  focused?: boolean;
  speaking?: boolean;
  group: ActivityGroup;
  obj: ActivityObj | undefined;
  colors: Record<string, string>;
  collapsed: boolean;
  isFavorite?: boolean;
  onToggleFavorite?: ((objId: string, isFavorite: boolean) => void) | undefined;
  onToggleHype?: ((objId: string, currentlyHyped: boolean) => void) | undefined;
  hypeRemaining?: number | undefined;
  hypeLimit?: number | undefined;
  onMuteOrigin?: ((origin: string) => void) | undefined;
}

const Post = ({
  author,
  linkAuthor = false,
  showMediaWithComments = false,
  richMode = false,
  reelsMode = false,
  focused = false,
  speaking = false,
  group,
  obj,
  colors,
  collapsed,
  isFavorite = false,
  onToggleFavorite,
  onToggleHype,
  hypeRemaining,
  hypeLimit,
  onMuteOrigin,
}: PostProps) => {
  const { newest } = group;
  const objId = newest.obj_id;
  const time = localTime(newest.created_at);
  const comments = group.items.filter((item) => item.kind === "comments");
  const nonComments = group.items.filter((item) => item.kind !== "comments");
  const savedTo = [
    ...new Map(
      group.items
        .flatMap((item) => item.groups ?? [])
        .map((g) => [g.id, g] as const),
    ).values(),
  ];
  const authorName = author
    ? getUserRealName(author.first_name, author.last_name) || author.username
    : "System";
  const hype = obj?.hype;
  const hyped = Boolean(hype?.hyped_by_me);
  const hypeCount = hype?.count ?? 0;
  const annotationOrigin =
    newest.kind === "annotations" && newest.detail ? newest.detail : null;
  const hypeTooltip = hyped
    ? "Remove hype to reclaim your weekly slot"
    : hypeRemaining !== undefined && hypeLimit !== undefined
      ? hypeRemaining > 0
        ? `Hype this source (${hypeRemaining}/${hypeLimit} left this week)`
        : `Weekly hype limit reached (0/${hypeLimit} left)`
      : "Hype this source";

  return (
    <Box data-testid="activityPost">
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
        {newest.gcn ? (
          <Avatar
            sx={{
              width: 40,
              height: 40,
              bgcolor: "rgba(139, 92, 246, 0.16)",
              color: "#8b5cf6",
            }}
          >
            <PublicIcon fontSize="small" />
          </Avatar>
        ) : author ? (
          <UserAvatar
            size={40}
            userId={linkAuthor ? author.id : null}
            firstName={author.first_name}
            lastName={author.last_name}
            username={author.username}
            gravatarUrl={author.gravatar_url}
            isBot={author.is_bot}
            noTooltip={!linkAuthor}
          />
        ) : (
          <Avatar
            sx={{
              width: 40,
              height: 40,
              bgcolor: "primary.main",
              color: "primary.contrastText",
              fontSize: "0.9rem",
              fontWeight: 600,
            }}
          >
            S
          </Avatar>
        )}
        <Box sx={{ minWidth: 0, flexGrow: 1 }}>
          <Typography variant="body2">
            {newest.gcn ? (
              <>
                <Box component="span" sx={{ fontWeight: 600 }}>
                  {newest.kind === "gcn_extractions"
                    ? newest.gcn.origin
                      ? newest.gcn.origin.charAt(0).toUpperCase() +
                        newest.gcn.origin.slice(1)
                      : "Circex"
                    : "GCN"}
                </Box>{" "}
                {newest.kind === "gcn_extractions"
                  ? "extracted a note for"
                  : "alert for"}{" "}
                <Link
                  component={RouterLink}
                  to={`/gcn_events/${newest.gcn.dateobs}`}
                  sx={{ fontWeight: 600 }}
                >
                  {newest.gcn.aliases[0] ||
                    dayjs.utc(newest.gcn.dateobs).format("YYMMDD HH:mm UTC")}
                </Link>
              </>
            ) : (
              <>
                {author && linkAuthor ? (
                  <Link
                    component={RouterLink}
                    to={`/user/${author.id}`}
                    sx={{ fontWeight: 600 }}
                  >
                    {authorName}
                  </Link>
                ) : (
                  <Box component="span" sx={{ fontWeight: 600 }}>
                    {authorName}
                  </Box>
                )}{" "}
                {joinVerbs(group.items)}{" "}
                {objId && (
                  <Link
                    component={RouterLink}
                    to={`/source/${objId}`}
                    sx={{ fontWeight: 600 }}
                  >
                    {objId}
                  </Link>
                )}
                {savedTo.length > 0 && <SavedTo groups={savedTo} />}
              </>
            )}
          </Typography>
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: 0.75,
            }}
          >
            <Tooltip title={time.format("YYYY-MM-DD HH:mm")}>
              <Typography variant="caption" color="textSecondary">
                {time.fromNow()}
              </Typography>
            </Tooltip>
            {newest.reason && (
              <>
                <Typography variant="caption" color="textSecondary">
                  ·
                </Typography>
                <Typography
                  variant="caption"
                  color="primary"
                  data-testid="activityReason"
                  sx={{ fontWeight: 500 }}
                >
                  {newest.reason}
                </Typography>
              </>
            )}
            {speaking && (
              <>
                <Typography variant="caption" color="textSecondary">
                  ·
                </Typography>
                <Box
                  component="span"
                  data-testid="speakingBadge"
                  sx={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 0.35,
                    color: "primary.main",
                    fontSize: "0.72rem",
                    fontWeight: 600,
                  }}
                >
                  <VolumeUpIcon sx={{ fontSize: 13 }} />
                  <span>Speaking</span>
                </Box>
              </>
            )}
          </Box>
        </Box>
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 0.5,
            flexShrink: 0,
          }}
        >
          {onMuteOrigin && annotationOrigin && (
            <Tooltip title={`Hide "${annotationOrigin}" annotations`}>
              <IconButton
                size="small"
                aria-label={`Hide ${annotationOrigin} annotations`}
                data-testid={`muteOrigin_${annotationOrigin}`}
                onClick={() => onMuteOrigin(annotationOrigin)}
                sx={{ color: "text.secondary" }}
              >
                <VisibilityOffOutlinedIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          )}
          {onToggleFavorite && objId && (
            <Tooltip
              title={isFavorite ? "Remove from favorites" : "Add to favorites"}
            >
              <IconButton
                size="small"
                aria-label={
                  isFavorite
                    ? `Remove ${objId} from favorites`
                    : `Add ${objId} to favorites`
                }
                data-testid={`favoriteButton_${objId}`}
                onClick={() => onToggleFavorite(objId, isFavorite)}
                sx={{
                  color: isFavorite ? "warning.main" : "text.secondary",
                  "&:hover": { color: "warning.main" },
                }}
              >
                {isFavorite ? (
                  <StarIcon fontSize="small" />
                ) : (
                  <StarBorderIcon fontSize="small" />
                )}
              </IconButton>
            </Tooltip>
          )}
          {onToggleHype && objId && (
            <Tooltip title={hypeTooltip}>
              <span>
                <ButtonBase
                  data-testid={`hypeButton_${objId}`}
                  aria-label={
                    hyped ? `Remove hype on ${objId}` : `Hype ${objId}`
                  }
                  disabled={!hyped && hypeRemaining === 0}
                  onClick={() => onToggleHype(objId, hyped)}
                  sx={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 0.5,
                    px: 1,
                    py: 0.375,
                    borderRadius: 999,
                    border: 1,
                    borderColor: hyped ? "warning.main" : "divider",
                    color: hyped ? "warning.main" : "text.secondary",
                    bgcolor: hyped ? "action.selected" : "transparent",
                    fontSize: "0.75rem",
                    fontWeight: 600,
                    opacity: !hyped && hypeRemaining === 0 ? 0.45 : 1,
                    transition: "transform 0.12s ease, border-color 0.15s ease",
                    "&:active": { transform: "scale(1.12)" },
                    "&:hover": {
                      borderColor: "warning.main",
                      color: "warning.main",
                    },
                  }}
                >
                  {hyped ? (
                    <LocalFireDepartmentIcon sx={{ fontSize: 16 }} />
                  ) : (
                    <LocalFireDepartmentOutlinedIcon sx={{ fontSize: 16 }} />
                  )}
                  <span>{hypeCount > 0 ? hypeCount : "Hype"}</span>
                </ButtonBase>
              </span>
            </Tooltip>
          )}
        </Box>
      </Box>
      {!collapsed && newest.gcn && (
        <GcnCardBody kind={newest.kind} gcn={newest.gcn} />
      )}
      {!collapsed && !newest.gcn && richMode && obj && (
        <QuickStatsRibbon
          obj={obj}
          highlightClass={
            newest.kind === "classifications" ? newest.detail : null
          }
        />
      )}
      {!collapsed &&
        !newest.gcn &&
        (comments.length ? (
          <>
            {richMode ? (
              <Box
                sx={{
                  mt: 1,
                  px: 1.5,
                  py: 0.75,
                  borderLeft: 3,
                  borderColor: "primary.main",
                  bgcolor: "action.hover",
                  borderRadius: "0 8px 8px 0",
                }}
              >
                <Comments items={comments} />
              </Box>
            ) : (
              <Comments items={comments} />
            )}
            {showMediaWithComments && (
              <>
                <Tags items={nonComments} />
                {objId &&
                  obj &&
                  (richMode ? (
                    <RichMedia
                      objId={objId}
                      obj={obj}
                      colors={colors}
                      primaryKind={newest.kind}
                      focused={focused}
                      reelsMode={reelsMode}
                    />
                  ) : (
                    <Media objId={objId} obj={obj} colors={colors} />
                  ))}
              </>
            )}
          </>
        ) : (
          <>
            <Tags
              items={
                richMode
                  ? group.items.filter((i) => i.kind !== "classifications")
                  : group.items
              }
            />
            {objId &&
              obj &&
              (richMode ? (
                <RichMedia
                  objId={objId}
                  obj={obj}
                  colors={colors}
                  primaryKind={newest.kind}
                  focused={focused}
                  reelsMode={reelsMode}
                />
              ) : (
                <Media objId={objId} obj={obj} colors={colors} />
              ))}
          </>
        ))}
    </Box>
  );
};

interface ActivityBurst {
  kind: "burst";
  groups: [ActivityGroup, ...ActivityGroup[]];
}

type DayEntry = ActivityGroup | ActivityBurst;

const isBurst = (entry: DayEntry): entry is ActivityBurst =>
  "kind" in entry && entry.kind === "burst";

const burstKey = (group: ActivityGroup): string | null => {
  if (group.items.length !== 1) return null;
  const item = group.newest;
  if (!item.author || !item.obj_id) return null;
  return `${item.author.id}|${item.kind}|${item.detail ?? ""}`;
};

// Collapse >= 3 consecutive same-day posts with identical (author, kind, detail)
// (e.g. a batch script annotating 50 sources) into one expandable summary card.
const collapseBursts = (groups: ActivityGroup[]): DayEntry[] => {
  const entries: DayEntry[] = [];
  let i = 0;
  while (i < groups.length) {
    const head = groups[i]!;
    const key = burstKey(head);
    if (!key) {
      entries.push(head);
      i += 1;
      continue;
    }
    const run: [ActivityGroup, ...ActivityGroup[]] = [head];
    let j = i + 1;
    while (j < groups.length) {
      const next = groups[j]!;
      if (burstKey(next) !== key) break;
      run.push(next);
      j += 1;
    }
    if (run.length >= 3) {
      entries.push({ kind: "burst", groups: run });
    } else {
      entries.push(...run);
    }
    i = j;
  }
  return entries;
};

interface BurstCardProps {
  burst: ActivityBurst;
  fallbackAuthor: ActivityAuthor | null;
  linkAuthor: boolean;
  onMuteOrigin?: ((origin: string) => void) | undefined;
  renderGroup: (group: ActivityGroup, index: number) => ReactNode;
}

const BurstCard = ({
  burst,
  fallbackAuthor,
  linkAuthor,
  onMuteOrigin,
  renderGroup,
}: BurstCardProps) => {
  const [expanded, setExpanded] = useState(false);
  const first = burst.groups[0].newest;
  const author = first.author !== undefined ? first.author : fallbackAuthor;
  const authorName = author
    ? getUserRealName(author.first_name, author.last_name) || author.username
    : "System";
  const time = localTime(first.created_at);
  const uniqueObjs = [
    ...new Set(
      burst.groups
        .map((g) => g.newest.obj_id)
        .filter((id): id is string => Boolean(id)),
    ),
  ];
  const previewObjs = uniqueObjs.slice(0, 4);
  const moreCount = uniqueObjs.length - previewObjs.length;
  const annotationOrigin =
    first.kind === "annotations" && first.detail ? first.detail : null;

  return (
    <Box data-testid="activityBurst">
      <Paper>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
          {author ? (
            <UserAvatar
              size={40}
              userId={linkAuthor ? author.id : null}
              firstName={author.first_name}
              lastName={author.last_name}
              username={author.username}
              gravatarUrl={author.gravatar_url}
              isBot={author.is_bot}
              noTooltip={!linkAuthor}
            />
          ) : (
            <Avatar sx={{ width: 40, height: 40 }}>S</Avatar>
          )}
          <Box sx={{ minWidth: 0, flexGrow: 1 }}>
            <Typography variant="body2">
              {author && linkAuthor ? (
                <Link
                  component={RouterLink}
                  to={`/user/${author.id}`}
                  sx={{ fontWeight: 600 }}
                >
                  {authorName}
                </Link>
              ) : (
                <Box component="span" sx={{ fontWeight: 600 }}>
                  {authorName}
                </Box>
              )}{" "}
              {ACTIVITY_VERBS[first.kind]} {burst.groups.length} sources
            </Typography>
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 0.75,
                mt: 0.25,
              }}
            >
              <Tooltip title={time.format("YYYY-MM-DD HH:mm")}>
                <Typography variant="caption" color="textSecondary">
                  {time.fromNow()}
                </Typography>
              </Tooltip>
              {first.detail && (
                <Chip size="small" variant="outlined" label={first.detail} />
              )}
              <Link
                component="button"
                variant="caption"
                underline="hover"
                onClick={() => setExpanded((prev) => !prev)}
              >
                {expanded ? "Collapse" : `Show all ${burst.groups.length}`}
              </Link>
            </Box>
            {!expanded && previewObjs.length > 0 && (
              <Typography
                variant="caption"
                color="textSecondary"
                sx={{ display: "block", mt: 0.5 }}
              >
                {previewObjs.map((objId, idx) => (
                  <Fragment key={objId}>
                    {idx > 0 && ", "}
                    <Link
                      component={RouterLink}
                      to={`/source/${objId}`}
                      sx={{ fontWeight: 600 }}
                    >
                      {objId}
                    </Link>
                  </Fragment>
                ))}
                {moreCount > 0 && ` and ${moreCount} more`}
              </Typography>
            )}
          </Box>
          {onMuteOrigin && annotationOrigin && (
            <Tooltip title={`Hide "${annotationOrigin}" annotations`}>
              <IconButton
                size="small"
                aria-label={`Hide ${annotationOrigin} annotations`}
                onClick={() => onMuteOrigin(annotationOrigin)}
                sx={{ color: "text.secondary" }}
              >
                <VisibilityOffOutlinedIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          )}
        </Box>
      </Paper>
      {expanded && (
        <Box
          sx={{
            display: "flex",
            flexDirection: "column",
            gap: 1,
            mt: 1,
            pl: 2,
            borderLeft: 2,
            borderColor: "divider",
          }}
        >
          {burst.groups.map((g, idx) => renderGroup(g, idx))}
        </Box>
      )}
    </Box>
  );
};

export interface ActivityFeedPage {
  items: ActivityItem[];
  has_more: boolean;
  objs: Record<string, ActivityObj>;
  filter_colors: Record<string, string>;
}

interface ActivityFeedProps {
  pages: ActivityFeedPage[] | undefined;
  fallbackAuthor?: ActivityAuthor | null;
  linkAuthor?: boolean;
  showMediaWithComments?: boolean;
  richMode?: boolean;
  voiceEnabled?: boolean;
  reelsMode?: boolean;
  collapseBurstRuns?: boolean;
  ranked?: boolean;
  collapsed: boolean;
  isFetching?: boolean;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  onFetchNextPage: () => void;
  autoLoad?: boolean;
  emptyMessage?: string | null;
  favorites?: Set<string> | undefined;
  onToggleFavorite?: ((objId: string, isFavorite: boolean) => void) | undefined;
  onToggleHype?: ((objId: string, currentlyHyped: boolean) => void) | undefined;
  hypeRemaining?: number | undefined;
  hypeLimit?: number | undefined;
  onMuteOrigin?: ((origin: string) => void) | undefined;
}

const groupKey = (group: ActivityGroup, index: number) =>
  `${group.newest.kind}-${group.newest.obj_id}-${group.newest.author?.id ?? ""}-${group.newest.created_at}-${index}`;

export const ActivityFeed = ({
  pages,
  fallbackAuthor = null,
  linkAuthor = false,
  showMediaWithComments = false,
  richMode = false,
  voiceEnabled = false,
  reelsMode = false,
  collapseBurstRuns = false,
  ranked = false,
  collapsed,
  isFetching = false,
  hasNextPage,
  isFetchingNextPage,
  onFetchNextPage,
  autoLoad = false,
  emptyMessage = null,
  favorites,
  onToggleFavorite,
  onToggleHype,
  hypeRemaining,
  hypeLimit,
  onMuteOrigin,
}: ActivityFeedProps) => {
  const flatItems = useMemo(
    () => (pages ?? []).flatMap((page) => page.items),
    [pages],
  );
  const days = useMemo(
    () => (ranked || reelsMode ? [] : groupByDay(flatItems)),
    [flatItems, ranked, reelsMode],
  );
  const objs = useMemo(
    () =>
      Object.assign({}, ...(pages ?? []).map((page) => page.objs)) as Record<
        string,
        ActivityObj
      >,
    [pages],
  );
  const colors = useMemo(
    () =>
      Object.assign(
        {},
        ...(pages ?? []).map((page) => page.filter_colors),
      ) as Record<string, string>,
    [pages],
  );

  const containerRef = useRef<HTMLDivElement | null>(null);
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const cardNodesRef = useRef<Map<string, HTMLDivElement>>(new Map());
  const fetchRef = useRef(onFetchNextPage);
  const pageCount = pages?.length ?? 0;

  const { cardMap, cardOrder } = useMemo(() => {
    const map = new Map<string, ActivityGroup>();
    const order: string[] = [];
    const record = (group: ActivityGroup, idx: number) => {
      const k = groupKey(group, idx);
      map.set(k, group);
      order.push(k);
    };
    if (ranked || reelsMode) {
      flatItems.forEach((item, idx) =>
        record({ newest: item, items: [item] }, idx),
      );
    } else {
      for (const { groups } of days) {
        const entries: DayEntry[] = collapseBurstRuns
          ? collapseBursts(groups)
          : groups;
        entries.forEach((entry, idx) => {
          if (!isBurst(entry)) record(entry, idx);
        });
      }
    }
    return { cardMap: map, cardOrder: order };
  }, [flatItems, days, ranked, reelsMode, collapseBurstRuns]);

  const [focusedKey, setFocusedKey] = useState<string | null>(null);
  const [speakingKey, setSpeakingKey] = useState<string | null>(null);

  useEffect(() => {
    fetchRef.current = onFetchNextPage;
  }, [onFetchNextPage]);

  useEffect(() => {
    if (!autoLoad || !hasNextPage || isFetchingNextPage) return undefined;
    const node = sentinelRef.current;
    if (!node || typeof IntersectionObserver === "undefined") return undefined;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          fetchRef.current();
        }
      },
      {
        root: reelsMode ? containerRef.current : null,
        rootMargin: "600px",
      },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [autoLoad, hasNextPage, isFetchingNextPage, pageCount, reelsMode]);

  // Track whichever card sits closest to the viewport center so auto-blink
  // and optional voice narration trigger naturally when the user pauses.
  useEffect(() => {
    if (!richMode || typeof IntersectionObserver === "undefined") {
      return undefined;
    }
    const ratios = new Map<string, number>();
    let settleTimer: number | undefined;
    const pickBest = () => {
      let bestKey: string | null = null;
      let bestScore = 0;
      const rootEl = reelsMode ? containerRef.current : null;
      const center = rootEl
        ? rootEl.getBoundingClientRect().top + rootEl.clientHeight / 2
        : window.innerHeight / 2;
      for (const [key, ratio] of ratios.entries()) {
        if (ratio <= 0.15) continue;
        const el = cardNodesRef.current.get(key);
        if (!el) continue;
        const rect = el.getBoundingClientRect();
        const dist = Math.abs(rect.top + rect.height / 2 - center);
        const score = ratio / (1 + dist / 300);
        if (score > bestScore) {
          bestScore = score;
          bestKey = key;
        }
      }
      if (bestKey) {
        window.clearTimeout(settleTimer);
        settleTimer = window.setTimeout(() => {
          setFocusedKey(bestKey);
        }, 250);
      }
    };

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const key = (entry.target as HTMLElement).dataset["cardKey"];
          if (!key) continue;
          if (entry.isIntersecting) {
            ratios.set(key, entry.intersectionRatio);
          } else {
            ratios.delete(key);
          }
        }
        pickBest();
      },
      {
        root: reelsMode ? containerRef.current : null,
        threshold: [0, 0.25, 0.5, 0.75, 1],
      },
    );

    for (const node of cardNodesRef.current.values()) {
      observer.observe(node);
    }
    return () => {
      window.clearTimeout(settleTimer);
      observer.disconnect();
    };
  }, [richMode, reelsMode, flatItems.length, ranked]);

  // Optional Web Speech API narration when pausing on a card.
  useEffect(() => {
    if (
      typeof window === "undefined" ||
      typeof window.speechSynthesis === "undefined"
    ) {
      return undefined;
    }
    if (!richMode || !voiceEnabled || !focusedKey) {
      window.speechSynthesis.cancel();
      return undefined;
    }
    const group = cardMap.get(focusedKey);
    if (!group) return undefined;
    const obj = group.newest.obj_id ? objs[group.newest.obj_id] : undefined;
    const text = buildNarrationText(group.items, obj);
    if (!text) return undefined;

    const timer = window.setTimeout(() => {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.rate = 1.08;
      utterance.onstart = () => setSpeakingKey(focusedKey);
      utterance.onend = () =>
        setSpeakingKey((prev) => (prev === focusedKey ? null : prev));
      utterance.onerror = () =>
        setSpeakingKey((prev) => (prev === focusedKey ? null : prev));
      window.speechSynthesis.speak(utterance);
    }, 300);

    return () => {
      window.clearTimeout(timer);
      window.speechSynthesis.cancel();
      setSpeakingKey((prev) => (prev === focusedKey ? null : prev));
    };
  }, [richMode, voiceEnabled, focusedKey, objs, cardMap]);

  // Keyboard shortcuts for effortless doom-scrolling: j/k step cards, h hypes, f favorites.
  useEffect(() => {
    if (!richMode) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (!cardOrder.length) return;
      const curIdx = focusedKey ? cardOrder.indexOf(focusedKey) : -1;
      if (event.key === "j" || event.key === "ArrowDown") {
        if (event.key === "ArrowDown" && !reelsMode) return;
        event.preventDefault();
        const nextKey = cardOrder[Math.min(curIdx + 1, cardOrder.length - 1)];
        if (nextKey) {
          setFocusedKey(nextKey);
          cardNodesRef.current
            .get(nextKey)
            ?.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      } else if (event.key === "k" || event.key === "ArrowUp") {
        if (event.key === "ArrowUp" && !reelsMode) return;
        event.preventDefault();
        const prevKey = cardOrder[Math.max(curIdx - 1, 0)];
        if (prevKey) {
          setFocusedKey(prevKey);
          cardNodesRef.current
            .get(prevKey)
            ?.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      } else if (event.key === "h" && focusedKey && onToggleHype) {
        const group = cardMap.get(focusedKey);
        const oid = group?.newest.obj_id;
        if (oid) {
          onToggleHype(oid, Boolean(objs[oid]?.hype?.hyped_by_me));
        }
      } else if (event.key === "f" && focusedKey && onToggleFavorite) {
        const group = cardMap.get(focusedKey);
        const oid = group?.newest.obj_id;
        if (oid) {
          onToggleFavorite(oid, Boolean(favorites?.has(oid)));
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    richMode,
    reelsMode,
    focusedKey,
    onToggleHype,
    onToggleFavorite,
    favorites,
    objs,
    cardMap,
    cardOrder,
  ]);

  if (!pages) {
    return (
      <Button secondary size="small" disabled sx={{ alignSelf: "center" }}>
        Loading...
      </Button>
    );
  }

  const refreshing = isFetching && !isFetchingNextPage;

  if (!flatItems.length) {
    return (
      <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
        {refreshing && <LinearProgress sx={{ borderRadius: 1 }} />}
        {emptyMessage && (
          <Typography variant="body2" color="textSecondary" sx={{ px: 1 }}>
            {emptyMessage}
          </Typography>
        )}
      </Box>
    );
  }

  const registerCardRef = (key: string) => (el: HTMLDivElement | null) => {
    if (el) {
      cardNodesRef.current.set(key, el);
    } else {
      cardNodesRef.current.delete(key);
    }
  };

  const renderPost = (group: ActivityGroup, index: number) => {
    const key = groupKey(group, index);
    const objId = group.newest.obj_id;
    const obj = objId ? objs[objId] : undefined;
    const isHypedCard = Boolean(richMode && (obj?.hype?.count ?? 0) > 0);
    const isGcnCard = Boolean(richMode && group.newest.gcn);
    const isFocused = richMode && focusedKey === key;

    const card = (
      <Paper
        key={key}
        sx={{
          ...(isHypedCard && {
            borderColor: "warning.main",
            boxShadow: "0 0 0 1px rgba(245, 158, 11, 0.25)",
          }),
          ...(isGcnCard && {
            borderLeft: 3,
            borderLeftColor: "#8b5cf6",
          }),
          ...(isFocused &&
            !isHypedCard && {
              borderColor: "primary.main",
            }),
          ...(reelsMode && {
            width: "100%",
            p: 2.5,
          }),
          transition: "border-color 0.2s ease, box-shadow 0.2s ease",
        }}
      >
        <Post
          author={
            group.newest.author !== undefined
              ? group.newest.author
              : fallbackAuthor
          }
          linkAuthor={linkAuthor}
          showMediaWithComments={showMediaWithComments}
          richMode={richMode}
          reelsMode={reelsMode}
          focused={isFocused}
          speaking={Boolean(voiceEnabled && speakingKey === key)}
          group={group}
          obj={obj}
          colors={colors}
          collapsed={collapsed}
          isFavorite={Boolean(objId && favorites?.has(objId))}
          onToggleFavorite={onToggleFavorite}
          onToggleHype={onToggleHype}
          hypeRemaining={hypeRemaining}
          hypeLimit={hypeLimit}
          onMuteOrigin={onMuteOrigin}
        />
      </Paper>
    );

    if (!richMode) return card;

    return (
      <Box
        key={key}
        ref={registerCardRef(key)}
        data-card-key={key}
        sx={
          reelsMode
            ? {
                scrollSnapAlign: "start",
                scrollSnapStop: "always",
                minHeight: "calc(100vh - 185px)",
                display: "flex",
                alignItems: "center",
                py: 1,
              }
            : undefined
        }
      >
        {card}
      </Box>
    );
  };

  const content =
    ranked || reelsMode
      ? flatItems.map((item, index) =>
          renderPost({ newest: item, items: [item] }, index),
        )
      : days.map(({ day, groups }) => {
          const entries: DayEntry[] = collapseBurstRuns
            ? collapseBursts(groups)
            : groups;
          return (
            <Box key={day}>
              <Divider sx={{ mb: 1 }}>
                <Typography variant="caption" color="textSecondary">
                  {dayLabel(day)}
                </Typography>
              </Divider>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 1.25 }}>
                {entries.map((entry, index) =>
                  isBurst(entry) ? (
                    <BurstCard
                      key={`burst-${entry.groups[0].newest.created_at}-${index}`}
                      burst={entry}
                      fallbackAuthor={fallbackAuthor}
                      linkAuthor={linkAuthor}
                      onMuteOrigin={onMuteOrigin}
                      renderGroup={renderPost}
                    />
                  ) : (
                    renderPost(entry, index)
                  ),
                )}
              </Box>
            </Box>
          );
        });

  return (
    <Box
      ref={containerRef}
      data-testid={reelsMode ? "reelsFeedContainer" : undefined}
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: reelsMode ? 0 : 1.25,
        opacity: refreshing ? 0.55 : 1,
        transition: "opacity 0.15s ease",
        ...(reelsMode && {
          height: "calc(100vh - 165px)",
          overflowY: "auto",
          scrollSnapType: "y mandatory",
          pr: 0.5,
        }),
      }}
    >
      {refreshing && <LinearProgress sx={{ borderRadius: 1 }} />}
      {content}
      {hasNextPage && (
        <Box
          ref={sentinelRef}
          sx={{
            display: "flex",
            justifyContent: "center",
            py: 1,
            ...(reelsMode && { scrollSnapAlign: "start" }),
          }}
        >
          <Button
            secondary
            size="small"
            disabled={isFetchingNextPage}
            onClick={onFetchNextPage}
          >
            {isFetchingNextPage ? "Loading..." : "Show more"}
          </Button>
        </Box>
      )}
    </Box>
  );
};

interface FeedProps {
  user: PublicProfile;
  kind: ActivityKind | null;
  collapsed: boolean;
  owner: boolean;
}

const Feed = ({ user, kind, collapsed, owner }: FeedProps) => {
  const { data, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useGetUserActivityInfiniteQuery({ id: user.id, kind });
  return (
    <ActivityFeed
      pages={data?.pages}
      fallbackAuthor={user}
      collapsed={collapsed}
      hasNextPage={hasNextPage}
      isFetchingNextPage={isFetchingNextPage}
      onFetchNextPage={() => fetchNextPage()}
      emptyMessage={owner ? "Hidden from your public profile." : null}
    />
  );
};

interface VisibilityToggleProps {
  shown: boolean;
  label: string;
  onToggle: () => void;
}

const VisibilityToggle = ({
  shown,
  label,
  onToggle,
}: VisibilityToggleProps) => (
  <Tooltip
    placement="right"
    title={
      shown ? "Shown on your public profile" : "Hidden from your public profile"
    }
  >
    <IconButton
      size="small"
      aria-label={`Toggle ${label} on public profile`}
      onClick={onToggle}
      sx={{ p: 0.25, color: "text.secondary" }}
    >
      {shown ? (
        <VisibilityIcon fontSize="small" />
      ) : (
        <VisibilityOffIcon fontSize="small" />
      )}
    </IconButton>
  </Tooltip>
);

interface ContributionsProps {
  counts: Record<ActivityKind, number>;
  owner: boolean;
  selected: ActivityKind | null;
  onSelect: (kind: ActivityKind | null) => void;
  collapsed: boolean;
  onCollapse: () => void;
}

const Contributions = ({
  counts,
  owner,
  selected,
  onSelect,
  collapsed,
  onCollapse,
}: ContributionsProps) => {
  const publicProfile =
    useGetProfileQuery().data?.preferences?.["publicProfile"] ?? {};
  const [updatePreferences] = useUpdateUserPreferencesMutation();
  const shown = (key: string) => publicProfile[key] ?? true;
  const toggle = (key: string) =>
    updatePreferences({ publicProfile: { [key]: !shown(key) } });

  const rows = ACTIVITY_LABELS.filter(([key]) => counts[key] > 0).map(
    ([key, label]) => ({ key, label, count: counts[key] }),
  );
  const total = rows.reduce((sum, row) => sum + row.count, 0);

  return (
    <Paper sx={{ px: 1, position: { md: "sticky" }, top: { md: 80 } }}>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          px: 1,
          mb: 0.5,
        }}
      >
        <Typography variant="subtitle2">Contributions</Typography>
        {rows.length > 0 && (
          <Link
            component="button"
            variant="caption"
            color="textSecondary"
            underline="hover"
            onClick={onCollapse}
          >
            {collapsed ? "Expand all" : "Collapse all"}
          </Link>
        )}
      </Box>
      {rows.length === 0 ? (
        <Typography variant="body2" color="textSecondary" sx={{ px: 1 }}>
          Nothing you have access to see.
        </Typography>
      ) : (
        [{ key: null, label: "All", count: total }, ...rows].map(
          ({ key, label, count }) => {
            const active = selected === key;
            const hidden =
              owner &&
              (key === null
                ? rows.every((row) => !shown(`activity_${row.key}`))
                : !shown(`activity_${key}`));
            return (
              <Box
                key={key ?? "all"}
                sx={{ display: "flex", alignItems: "center", gap: 0.5 }}
              >
                <ButtonBase
                  onClick={() => onSelect(key)}
                  sx={{
                    display: "flex",
                    justifyContent: "space-between",
                    flexGrow: 1,
                    px: 1,
                    py: 0.5,
                    borderRadius: 1,
                    opacity: hidden ? 0.5 : 1,
                    bgcolor: active ? "action.selected" : "transparent",
                    "&:hover": {
                      bgcolor: active ? "action.selected" : "action.hover",
                    },
                  }}
                >
                  <Typography
                    variant="body2"
                    color={active ? "textPrimary" : "textSecondary"}
                    sx={{ fontWeight: active ? 600 : 400 }}
                  >
                    {label}
                  </Typography>
                  <Typography variant="body2" sx={{ fontWeight: 600 }}>
                    {count.toLocaleString()}
                  </Typography>
                </ButtonBase>
                {owner &&
                  (key === null ? (
                    <Box sx={{ width: 24, flexShrink: 0 }} />
                  ) : (
                    <VisibilityToggle
                      shown={shown(`activity_${key}`)}
                      label={label}
                      onToggle={() => toggle(`activity_${key}`)}
                    />
                  ))}
              </Box>
            );
          },
        )
      )}
    </Paper>
  );
};

const ProfileActivity = ({ user }: { user: PublicProfile }) => {
  const [kind, setKind] = useState<ActivityKind | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const { data } = useGetUserActivityInfiniteQuery({ id: user.id, kind: null });
  const owner = useGetProfileQuery().data?.id === user.id;
  const counts = data?.pages[0]?.counts;
  if (!counts) return null;

  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: {
          xs: "minmax(0, 1fr)",
          md: "300px minmax(0, 1fr)",
        },
        alignItems: "start",
        gap: 2,
        mt: 2,
      }}
    >
      <Contributions
        counts={counts}
        owner={owner}
        selected={kind}
        onSelect={setKind}
        collapsed={collapsed}
        onCollapse={() => setCollapsed(!collapsed)}
      />
      {Object.values(counts).some((count) => count > 0) && (
        <Feed user={user} kind={kind} collapsed={collapsed} owner={owner} />
      )}
    </Box>
  );
};

export default ProfileActivity;
