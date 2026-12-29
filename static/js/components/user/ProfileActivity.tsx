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
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import VisibilityIcon from "@mui/icons-material/Visibility";
import VisibilityOffIcon from "@mui/icons-material/VisibilityOff";

import Button from "../Button";
import Paper from "../Paper";
import UserAvatar, { getUserRealName } from "./UserAvatar";
import CutoutImage from "../thumbnail/CutoutImage";
import { isPlaceholder } from "../thumbnail/ThumbnailList";
import {
  AstroNoteDetails,
  CircularLink,
  GcnDetails,
  GcnExtractionDetails,
  gcnLabel,
} from "../newsfeed/ExternalDetails";
import { ClassificationPill } from "../widget/SourceList";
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
  ActivitySpectrum,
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

const ACTIVITY_VERBS: Partial<Record<ActivityKind, string>> = {
  sources_saved: "saved",
  classifications: "classified",
  comments: "commented on",
  annotations: "annotated",
  spectra: "uploaded a spectrum of",
  followup_requests: "requested follow-up of",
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
      !item.astronote &&
      !group.newest.astronote &&
      group.newest.obj_id === item.obj_id &&
      authorKey(group.newest) === authorKey(item)
    ) {
      group.items.push(item);
    } else {
      current.groups.push({ newest: item, items: [item] });
    }
    return days;
  }, []);

const burstKey = ({ newest, items }: ActivityGroup) =>
  items.length === 1 &&
  newest.author &&
  newest.obj_id &&
  ["annotations", "comments"].includes(newest.kind)
    ? `${newest.author.id}|${newest.kind}|${newest.detail}`
    : null;

const groupBursts = (groups: ActivityGroup[]) =>
  groups.reduce<ActivityGroup[][]>((runs, group) => {
    const run = runs[runs.length - 1];
    const key = burstKey(group);
    if (run?.[0] && key && burstKey(run[0]) === key) {
      run.push(group);
    } else {
      runs.push([group]);
    }
    return runs;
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

const SpectrumTile = ({ spectrum }: { spectrum: ActivitySpectrum }) => {
  const waves = spectrum.points.map(([wave]) => wave);
  const [w0, w1] = [Math.min(...waves), Math.max(...waves)];
  const path = spectrum.points
    .map(
      ([wave, flux]) =>
        `${20 + (74 * (wave - w0)) / (w1 - w0 || 1)},${78 - 70 * flux}`,
    )
    .join(" ");

  return (
    <Box sx={{ ...TILE, color: "text.secondary" }}>
      <svg
        viewBox="0 0 100 100"
        width="100%"
        height="100%"
        style={{ display: "block" }}
      >
        <path
          d="M18 4 V82 H97"
          fill="none"
          stroke="currentColor"
          strokeOpacity={0.6}
          strokeWidth={0.6}
        />
        <Box
          component="polyline"
          points={path}
          fill="none"
          stroke="currentColor"
          strokeWidth={0.7}
          sx={{ color: "primary.main" }}
        />
        <g fill="currentColor" fontSize={5}>
          <text x={18} y={88}>
            {Math.round(w0)}
          </text>
          <text x={97} y={88} textAnchor="end">
            {Math.round(w1)}
          </text>
        </g>
        <g fill="currentColor" fillOpacity={0.7} fontSize={4}>
          <text x={57} y={96} textAnchor="middle">
            Å
          </text>
          <text x={12} y={43} textAnchor="middle" transform="rotate(-90 12 43)">
            flux
          </text>
        </g>
      </svg>
    </Box>
  );
};

interface MediaProps {
  objId: string;
  obj: ActivityObj;
  colors: Record<string, string>;
  spectrum: ActivitySpectrum | null;
}

const Media = ({ objId, obj, colors, spectrum }: MediaProps) => {
  const [failed, setFailed] = useState<string[]>([]);
  const stamps = obj.thumbnails
    .filter(
      (t) => !isPlaceholder(t.public_url) && !failed.includes(t.public_url),
    )
    .slice(0, spectrum ? 2 : 3);
  const curve = obj.photometry.length > 1;
  if (!stamps.length && !curve && !spectrum) return null;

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
      {spectrum && <SpectrumTile spectrum={spectrum} />}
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

interface TagsProps {
  items: ActivityItem[];
  obj?: ActivityObj | undefined;
}

const Tags = ({ items, obj }: TagsProps) => {
  const tags = items.filter((item) => item.detail);
  const last = obj?.photometry[obj.photometry.length - 1];
  const facts = [
    obj?.redshift != null && `z = ${Number(obj.redshift.toFixed(4))}`,
    last && `${last[2]} ${last[1].toFixed(1)}`,
    obj?.ml_disagreement &&
      `Classifiers disagree: ${obj.ml_disagreement.scores
        .map(
          ({ classification, probability }) =>
            `${classification} ${Math.round(probability * 100)}%`,
        )
        .join(", ")}`,
  ].filter(Boolean);
  const classification =
    !items.some((item) => item.kind === "classifications") &&
    obj?.classification?.name;
  if (!tags.length && !facts.length && !classification) return null;

  return (
    <Box
      sx={{
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        columnGap: 1,
        rowGap: 0.5,
        mt: 1,
      }}
    >
      {tags.map((item, index) => (
        <Chip
          key={`${item.kind}-${item.created_at}-${index}`}
          size="small"
          variant="outlined"
          label={item.detail}
        />
      ))}
      {classification && (
        <ClassificationPill>{classification}</ClassificationPill>
      )}
      {facts.map((fact) => (
        <Typography key={String(fact)} variant="caption" color="textSecondary">
          {fact}
        </Typography>
      ))}
    </Box>
  );
};

const PostSentence = ({ group }: { group: ActivityGroup }) => {
  const { kind, obj_id: objId, gcn, astronote } = group.newest;
  const savedTo = [
    ...new Map(
      group.items
        .flatMap((item) => item.groups ?? [])
        .map((g) => [g.id, g] as const),
    ).values(),
  ];
  const source = objId && (
    <Link
      component={RouterLink}
      to={`/source/${objId}`}
      sx={{ fontWeight: 600 }}
    >
      {objId}
    </Link>
  );

  if (gcn) {
    return (
      <>
        {kind === "gcn_extractions" ? (
          <>
            <CircularLink id={gcn.circular_id} /> on{" "}
          </>
        ) : (
          "New GCN event "
        )}
        <Link
          component={RouterLink}
          to={`/gcn_events/${gcn.dateobs}`}
          sx={{ fontWeight: 600 }}
        >
          {gcnLabel(gcn)}
        </Link>
      </>
    );
  }
  if (astronote) {
    return (
      <>
        <Link
          href={astronote.url}
          target="_blank"
          rel="noreferrer"
          sx={{ fontWeight: 600 }}
        >
          AstroNote {astronote.astronote_id}
        </Link>
        {source && astronote.matched_objs.length === 1 && <> on {source}</>}
      </>
    );
  }
  return (
    <>
      {joinVerbs(group.items)} {source}
      {savedTo.length > 0 && <SavedTo groups={savedTo} />}
    </>
  );
};

type RenderActions = (
  item: ActivityItem,
  obj: ActivityObj | undefined,
) => ReactNode;

interface PostProps {
  author: ActivityAuthor | null;
  linkAuthor?: boolean;
  group: ActivityGroup;
  obj: ActivityObj | undefined;
  colors: Record<string, string>;
  collapsed: boolean;
  renderActions?: RenderActions | undefined;
}

const Post = ({
  author,
  linkAuthor = false,
  group,
  obj,
  colors,
  collapsed,
  renderActions,
}: PostProps) => {
  const { newest } = group;
  const objId = newest.obj_id;
  const time = localTime(newest.created_at);
  const comments = group.items.filter((item) => item.kind === "comments");
  const external = newest.gcn ? "GCN" : newest.astronote ? "TNS" : null;
  const authorName = author
    ? getUserRealName(author.first_name, author.last_name) || author.username
    : "System";

  return (
    <Box data-testid="activityPost">
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
        {author && !external ? (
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
            {external ?? "S"}
          </Avatar>
        )}
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="body2">
            {external ? null : author && linkAuthor ? (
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
            <PostSentence group={group} />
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
          </Box>
        </Box>
      </Box>
      {!collapsed && (
        <>
          {newest.kind === "gcn_events" && newest.gcn && (
            <GcnDetails gcn={newest.gcn} />
          )}
          {newest.kind === "gcn_extractions" && newest.gcn && (
            <GcnExtractionDetails
              gcn={newest.gcn}
              detail={newest.detail}
              showBody
            />
          )}
          {newest.astronote && (
            <AstroNoteDetails astronote={newest.astronote} showAbstract />
          )}
          <Tags
            items={comments.length || external ? [] : group.items}
            obj={renderActions && obj}
          />
          {comments.length ? (
            <Comments items={comments} />
          ) : (
            objId &&
            obj &&
            (!newest.astronote ||
              newest.astronote.matched_objs.length === 1) && (
              <Media
                objId={objId}
                obj={obj}
                colors={colors}
                spectrum={
                  group.items.some((item) => item.kind === "spectra")
                    ? (obj.spectrum ?? null)
                    : null
                }
              />
            )
          )}
          {renderActions?.(newest, obj)}
        </>
      )}
    </Box>
  );
};

interface BurstProps {
  run: ActivityGroup[];
  renderPost: (group: ActivityGroup, index: number) => ReactNode;
}

const Burst = ({ run, renderPost }: BurstProps) => {
  const [expanded, setExpanded] = useState(false);
  const { author, kind, detail, created_at } = run[0]!.newest;
  const objIds = [...new Set(run.map(({ newest }) => newest.obj_id!))];
  if (!author) return null;

  return (
    <>
      <Paper>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
          <UserAvatar
            size={40}
            userId={author.id}
            firstName={author.first_name}
            lastName={author.last_name}
            username={author.username}
            gravatarUrl={author.gravatar_url}
            isBot={author.is_bot}
          />
          <Box sx={{ minWidth: 0 }}>
            <Typography variant="body2">
              <Link
                component={RouterLink}
                to={`/user/${author.id}`}
                sx={{ fontWeight: 600 }}
              >
                {getUserRealName(author.first_name, author.last_name) ||
                  author.username}
              </Link>{" "}
              {ACTIVITY_VERBS[kind]} {objIds.length} sources
            </Typography>
            <Typography variant="caption" color="textSecondary">
              {localTime(created_at).fromNow()} · {detail}
            </Typography>
          </Box>
          <Button
            size="small"
            sx={{ ml: "auto", textTransform: "none", flexShrink: 0 }}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? "Collapse" : "Show all"}
          </Button>
        </Box>
      </Paper>
      {expanded && run.map(renderPost)}
    </>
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
  ranked?: boolean;
  collapsed: boolean;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  onFetchNextPage: () => void;
  autoLoad?: boolean;
  emptyMessage?: string | null;
  renderActions?: RenderActions;
  getItemKey?: ((item: ActivityItem) => string | null) | undefined;
  activeItemKey?: string | null | undefined;
}

export const ActivityFeed = ({
  pages,
  fallbackAuthor = null,
  linkAuthor = false,
  ranked = false,
  collapsed,
  hasNextPage,
  isFetchingNextPage,
  onFetchNextPage,
  autoLoad = false,
  emptyMessage = null,
  renderActions,
  getItemKey,
  activeItemKey = null,
}: ActivityFeedProps) => {
  const flatItems = useMemo(
    () => (pages ?? []).flatMap((page) => page.items),
    [pages],
  );
  const days = useMemo(
    () => (ranked ? [] : groupByDay(flatItems)),
    [flatItems, ranked],
  );
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const fetchRef = useRef(onFetchNextPage);
  const pageCount = pages?.length ?? 0;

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
      { rootMargin: "600px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [autoLoad, hasNextPage, isFetchingNextPage, pageCount]);

  if (!pages) {
    return (
      <Button secondary size="small" disabled sx={{ alignSelf: "center" }}>
        Loading...
      </Button>
    );
  }

  if (!flatItems.length) {
    return emptyMessage ? (
      <Typography variant="body2" color="textSecondary" sx={{ px: 1 }}>
        {emptyMessage}
      </Typography>
    ) : null;
  }

  const objs = Object.assign({}, ...pages.map((page) => page.objs));
  const colors = Object.assign({}, ...pages.map((page) => page.filter_colors));
  const renderPost = (group: ActivityGroup, index: number) => {
    const impressionKey = getItemKey ? getItemKey(group.newest) : null;
    const isActive = Boolean(activeItemKey && impressionKey === activeItemKey);
    return (
      <Paper
        key={`${group.newest.kind}-${group.newest.obj_id}-${group.newest.author?.id ?? ""}-${group.newest.created_at}-${index}`}
        data-impression-key={impressionKey ?? undefined}
        {...(isActive
          ? {
              sx: {
                outline: 2,
                outlineColor: "primary.main",
                outlineOffset: -2,
              },
            }
          : {})}
      >
        <Post
          author={
            group.newest.author !== undefined
              ? group.newest.author
              : fallbackAuthor
          }
          linkAuthor={linkAuthor}
          group={group}
          obj={group.newest.obj_id ? objs[group.newest.obj_id] : undefined}
          colors={colors}
          collapsed={collapsed}
          renderActions={renderActions}
        />
      </Paper>
    );
  };

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
      {ranked
        ? flatItems.map((item, index) =>
            renderPost({ newest: item, items: [item] }, index),
          )
        : days.map(({ day, groups }) => (
            <Box key={day}>
              <Divider sx={{ mb: 1 }}>
                <Typography variant="caption" color="textSecondary">
                  {dayLabel(day)}
                </Typography>
              </Divider>
              <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
                {groupBursts(groups).map((run, index) =>
                  run.length > 2 ? (
                    <Burst
                      key={`burst-${run[0]!.newest.created_at}-${index}`}
                      run={run}
                      renderPost={renderPost}
                    />
                  ) : (
                    run.map((group, i) => renderPost(group, index + i))
                  ),
                )}
              </Box>
            </Box>
          ))}
      {hasNextPage && (
        <Box
          ref={sentinelRef}
          sx={{ display: "flex", justifyContent: "center", py: 1 }}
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
