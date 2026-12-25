import { ReactNode, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Link as RouterLink } from "react-router-dom";

import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ArticleIcon from "@mui/icons-material/Article";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import FlareIcon from "@mui/icons-material/Flare";
import FlareOutlinedIcon from "@mui/icons-material/FlareOutlined";
import PublicIcon from "@mui/icons-material/Public";
import StarIcon from "@mui/icons-material/Star";
import StarBorderIcon from "@mui/icons-material/StarBorder";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import UserAvatar, { getUserRealName } from "../user/UserAvatar";
import { ACTIVITY_REACTION_OPTIONS } from "../user/ProfileActivity";
import { rehypeEmoji } from "../comment/rehypeEmoji";
import {
  AstroNoteCardBody,
  GcnCardBody,
  classificationAccent,
} from "../newsfeed/RichFeedMedia";
import { ChocolateBetBar } from "../newsfeed/FeedExtras";
import {
  useAddToFavoritesMutation,
  useGetFavoritesQuery,
  useRemoveFromFavoritesMutation,
} from "../../ducks/favorites";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import {
  NewsFeedMode,
  useAddSourceReactionMutation,
  useGetNewsFeedQuery,
  useHighlightSourceMutation,
  usePlaceSourcePredictionMutation,
  useRemoveSourceReactionMutation,
  useUnhighlightSourceMutation,
  useWithdrawSourcePredictionMutation,
} from "../../ducks/newsFeed";
import type { SourceReactionKind } from "../../ducks/users";
import { useActiveTeam } from "../../ducks/teams";
import WidgetCard, { WidgetEmpty, muted } from "./WidgetCard";
import WidgetPrefsDialog from "./WidgetPrefsDialog";
import WidgetLoading from "./WidgetLoading";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const defaultPrefs = {
  numItems: "10",
  categories: {
    classifications: true,
    comments: true,
    photometry: true,
    sources: true,
    spectra: true,
    gcnEvents: true,
    gcnExtractions: true,
    tnsAstroNotes: true,
    includeCommentsFromBots: false,
    includeAutomaticSaves: false,
    includeAutomaticUploads: false,
  },
};

const EntityLink = ({ to, children }: { to: string; children: ReactNode }) => (
  <Link
    component={RouterLink}
    to={to}
    underline="none"
    sx={{
      color: "text.primary",
      fontWeight: 600,
      transition: "color 0.15s",
      "&:hover": { color: "primary.main" },
    }}
  >
    {children}
  </Link>
);

const ColoredClassChip = ({ name }: { name: string }) => {
  const accent = classificationAccent(name);
  return (
    <Chip
      size="small"
      label={name}
      sx={{
        height: 18,
        fontSize: "0.68rem",
        fontWeight: 700,
        color: accent.fg,
        bgcolor: accent.bg,
        border: 1,
        borderColor: accent.border,
        "& .MuiChip-label": { px: 0.75 },
      }}
    />
  );
};

const ItemSentence = ({ item }: { item: any }) => {
  const author = item.author_info;
  const actor = author && (
    <EntityLink to={`/user/${author.id}`}>
      {getUserRealName(author.first_name, author.last_name) || author.username}
    </EntityLink>
  );
  const instrument = item.instrument && (
    <EntityLink to={`/instrument/${item.instrument.id}`}>
      {item.instrument.name}
    </EntityLink>
  );

  switch (item.type) {
    case "source":
      return (
        <>
          {actor ? <>{actor} saved to </> : "Saved to "}
          <EntityLink to={`/group/${item.group.id}`}>
            {item.group.name}
          </EntityLink>
        </>
      );
    case "classification":
      return (
        <>
          {actor} classified as <ColoredClassChip name={item.classified_as} />
        </>
      );
    case "spectrum":
      return (
        <>
          {actor} uploaded a {instrument} spectrum
        </>
      );
    case "photometry":
      return (
        <>
          {actor} uploaded {instrument} follow-up photometry
        </>
      );
    case "comment":
      return <>{actor} commented</>;
    case "gcn_event":
      return (
        <>
          <Box component="span" sx={{ fontWeight: 600, color: "text.primary" }}>
            GCN
          </Box>{" "}
          alert
        </>
      );
    case "gcn_extraction":
      return (
        <>
          <Box component="span" sx={{ fontWeight: 600, color: "text.primary" }}>
            {item.gcn?.origin
              ? item.gcn.origin.charAt(0).toUpperCase() +
                item.gcn.origin.slice(1)
              : "Circex"}
          </Box>{" "}
          extracted a GCN note
        </>
      );
    case "tns_astronote":
      return (
        <>
          <Box component="span" sx={{ fontWeight: 600, color: "text.primary" }}>
            TNS AstroNote
          </Box>
          {item.astronote?.astronote_id
            ? ` ${item.astronote.astronote_id}`
            : ""}
          {item.source_id && (
            <>
              {" "}
              · matches{" "}
              <EntityLink to={`/source/${item.source_id}`}>
                {item.source_id}
              </EntityLink>
            </>
          )}
        </>
      );
    default:
      return item.message;
  }
};

interface MiniThumbProps {
  sourceId: string;
  thumbnailUrl: string;
  blinkUrls?: [string, string] | undefined;
  hovered: boolean;
}

const MiniThumb = ({
  sourceId,
  thumbnailUrl,
  blinkUrls,
  hovered,
}: MiniThumbProps) => {
  const [frame, setFrame] = useState(0);

  useEffect(() => {
    if (!hovered || !blinkUrls) return undefined;
    const timer = window.setInterval(() => {
      setFrame((prev) => (prev + 1) % 2);
    }, 550);
    return () => window.clearInterval(timer);
  }, [hovered, blinkUrls]);

  const src = hovered && blinkUrls ? blinkUrls[frame % 2]! : thumbnailUrl;

  return (
    <Box
      component={RouterLink}
      to={`/source/${sourceId}`}
      sx={{
        position: "relative",
        width: 44,
        height: 44,
        borderRadius: 1.5,
        overflow: "hidden",
        bgcolor: "#090b10",
        flexShrink: 0,
        border: 1,
        borderColor: hovered && blinkUrls ? "primary.main" : "divider",
      }}
    >
      <img
        src={src}
        alt={sourceId}
        loading="lazy"
        style={{
          width: "100%",
          height: "100%",
          objectFit: "cover",
          display: "block",
        }}
      />
    </Box>
  );
};

interface NewsFeedItemProps {
  item: any;
  isFavorite: boolean;
  onToggleFavorite: (objId: string, isFavorite: boolean) => void;
  onToggleHighlight: (objId: string, highlighted: boolean) => void;
  onToggleReaction: (
    objId: string,
    reaction: SourceReactionKind,
    reacted: boolean,
  ) => void;
  onPlacePrediction: (objId: string, prediction: string) => void;
  onWithdrawPrediction: (objId: string) => void;
}

const NewsFeedItem = ({
  item,
  isFavorite,
  onToggleFavorite,
  onToggleHighlight,
  onToggleReaction,
  onPlacePrediction,
  onWithdrawPrediction,
}: NewsFeedItemProps) => {
  const [hovered, setHovered] = useState(false);
  const time = dayjs.utc(`${item.time}Z`);
  const isGcn = item.type === "gcn_event" || item.type === "gcn_extraction";
  const isAstroNote = item.type === "tns_astronote";
  const highlighted = Boolean(item.highlight?.highlighted_by_me);
  const highlightCount = item.highlight?.count ?? 0;

  const avatar = isGcn ? (
    <Avatar
      sx={{
        width: 32,
        height: 32,
        bgcolor: "rgba(139, 92, 246, 0.16)",
        color: "#8b5cf6",
      }}
    >
      <PublicIcon sx={{ fontSize: 18 }} />
    </Avatar>
  ) : isAstroNote ? (
    <Avatar
      sx={{
        width: 32,
        height: 32,
        bgcolor: "rgba(16, 185, 129, 0.16)",
        color: "#10b981",
      }}
    >
      <ArticleIcon sx={{ fontSize: 18 }} />
    </Avatar>
  ) : item.type === "source" && !item.author_info ? (
    <Tooltip title="New source" arrow placement="top-start">
      <Avatar
        sx={{
          width: 32,
          height: 32,
          bgcolor: "primary.main",
          color: "primary.contrastText",
          fontSize: "0.8rem",
          fontWeight: 600,
        }}
      >
        S
      </Avatar>
    </Tooltip>
  ) : (
    <UserAvatar
      size={32}
      userId={item.author_info.id}
      firstName={item.author_info.first_name}
      lastName={item.author_info.last_name}
      username={item.author_info.username}
      gravatarUrl={item.author_info.gravatar_url}
      isBot={item.author_info?.is_bot || false}
    />
  );

  return (
    <Box
      data-testid="newsFeedItem"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      sx={{
        display: "flex",
        alignItems: "flex-start",
        gap: 1.25,
        py: 1,
        px: 1,
        mx: -1,
        borderRadius: 2,
        borderLeft: 2,
        borderLeftColor: isGcn
          ? "#8b5cf6"
          : isAstroNote
            ? "#10b981"
            : highlightCount > 0
              ? "warning.main"
              : "transparent",
        transition: "background-color 0.15s",
        "&:hover": { bgcolor: muted(0.05) },
      }}
    >
      <Box sx={{ flexShrink: 0, pt: 0.25 }}>{avatar}</Box>
      <Box sx={{ minWidth: 0, flex: 1 }}>
        <Typography
          variant="body2"
          sx={{ color: "text.secondary", overflowWrap: "anywhere" }}
        >
          <ItemSentence item={item} />
        </Typography>
        {isGcn && item.gcn && (
          <GcnCardBody
            kind={
              item.type === "gcn_extraction" ? "gcn_extractions" : "gcn_events"
            }
            gcn={item.gcn}
            compact
          />
        )}
        {isAstroNote && item.astronote && (
          <AstroNoteCardBody astronote={item.astronote} compact />
        )}
        {item.type === "comment" && (
          <Box
            sx={{
              typography: "body2",
              mt: 0.5,
              px: 1.25,
              py: 0.75,
              borderRadius: "0 6px 6px 0",
              borderLeft: 2,
              borderColor: "primary.main",
              bgcolor: muted(0.05),
              overflowWrap: "anywhere",
              display: "-webkit-box",
              WebkitLineClamp: 3,
              WebkitBoxOrient: "vertical",
              overflow: "hidden",
              "& p": { m: 0 },
            }}
          >
            <ReactMarkdown rehypePlugins={[rehypeEmoji]}>
              {item.message.replace(
                /(?<!\w)([@#])([\w-@]+)/g,
                (_match: string, symbol: string, username: string) =>
                  `**${symbol}${username}**`,
              )}
            </ReactMarkdown>
          </Box>
        )}
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            columnGap: 0.75,
            rowGap: 0.25,
            mt: 0.5,
            typography: "caption",
            color: "text.secondary",
          }}
        >
          {item.source_id && (
            <Link
              component={RouterLink}
              to={`/source/${item.source_id}`}
              sx={{ fontWeight: 600 }}
            >
              {item.source_id}
            </Link>
          )}
          {item.classification &&
            item.classification !== item.classified_as &&
            !isGcn && <ColoredClassChip name={item.classification} />}
          {item.ml_disagreement?.classes?.length >= 2 && (
            <Tooltip title="ML classifiers disagree on incompatible taxonomy branches">
              <Chip
                size="small"
                icon={
                  <CompareArrowsIcon sx={{ fontSize: 12, color: "#d97706" }} />
                }
                label={`ML clash: ${item.ml_disagreement.classes.slice(0, 2).join(" vs ")}`}
                sx={{
                  height: 18,
                  fontSize: "0.65rem",
                  fontWeight: 700,
                  color: "#d97706",
                  bgcolor: "rgba(245, 158, 11, 0.14)",
                  border: 1,
                  borderColor: "rgba(245, 158, 11, 0.4)",
                  "& .MuiChip-label": { px: 0.6 },
                }}
              />
            </Tooltip>
          )}
          {item.redshift != null && (
            <Typography variant="caption" color="textSecondary">
              z = {Number(item.redshift).toFixed(3)}
            </Typography>
          )}
          {item.reason && (
            <Typography
              variant="caption"
              color="primary"
              sx={{ fontWeight: 600 }}
            >
              · {item.reason}
            </Typography>
          )}
          {item.source_id && (
            <Box component="span" sx={{ color: muted(0.3) }}>
              ·
            </Box>
          )}
          <Tooltip
            title={`${time.format("YYYY-MM-DD HH:mm:ss")} UTC`}
            placement="top"
          >
            <span>{dayjs().to(time)}</span>
          </Tooltip>
          {item.source_id && (
            <Box
              sx={{
                ml: "auto",
                display: "inline-flex",
                alignItems: "center",
                gap: 0.25,
              }}
            >
              {ACTIVITY_REACTION_OPTIONS.map(({ key, emoji, label }) => {
                const entry = item.reactions?.[key];
                const count = entry?.count ?? 0;
                const reacted = Boolean(entry?.reacted_by_me);
                if (!count && !hovered) return null;
                return (
                  <Tooltip key={key} title={label}>
                    <ButtonBase
                      aria-label={`${label} on ${item.source_id}`}
                      onClick={() =>
                        onToggleReaction(item.source_id, key, reacted)
                      }
                      sx={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 0.2,
                        px: 0.45,
                        py: 0.1,
                        borderRadius: 999,
                        border: 1,
                        borderColor: reacted ? "primary.main" : "transparent",
                        fontSize: "0.66rem",
                        fontWeight: 600,
                        color: reacted ? "primary.main" : "text.secondary",
                        "&:hover": { borderColor: "primary.main" },
                      }}
                    >
                      <span>{emoji}</span>
                      {count > 0 && <span>{count}</span>}
                    </ButtonBase>
                  </Tooltip>
                );
              })}
              <Tooltip
                title={
                  isFavorite ? "Remove from favorites" : "Add to favorites"
                }
              >
                <IconButton
                  size="small"
                  aria-label={
                    isFavorite
                      ? `Remove ${item.source_id} from favorites`
                      : `Add ${item.source_id} to favorites`
                  }
                  onClick={() => onToggleFavorite(item.source_id, isFavorite)}
                  sx={{
                    p: 0.25,
                    color: isFavorite ? "warning.main" : "text.secondary",
                    opacity: isFavorite || hovered ? 1 : 0.45,
                  }}
                >
                  {isFavorite ? (
                    <StarIcon sx={{ fontSize: 15 }} />
                  ) : (
                    <StarBorderIcon sx={{ fontSize: 15 }} />
                  )}
                </IconButton>
              </Tooltip>
              <Tooltip
                title={
                  highlighted ? "Remove highlight" : "Highlight this source"
                }
              >
                <ButtonBase
                  data-testid={`widgetHighlightButton_${item.source_id}`}
                  aria-label={
                    highlighted
                      ? `Remove highlight on ${item.source_id}`
                      : `Highlight ${item.source_id}`
                  }
                  onClick={() => onToggleHighlight(item.source_id, highlighted)}
                  sx={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 0.25,
                    px: 0.6,
                    py: 0.15,
                    borderRadius: 999,
                    border: 1,
                    borderColor:
                      highlighted || highlightCount > 0
                        ? "warning.main"
                        : "transparent",
                    color:
                      highlighted || highlightCount > 0
                        ? "warning.main"
                        : "text.secondary",
                    fontSize: "0.68rem",
                    fontWeight: 700,
                    opacity:
                      highlighted || highlightCount > 0 || hovered ? 1 : 0.45,
                    "&:hover": {
                      borderColor: "warning.main",
                      color: "warning.main",
                      opacity: 1,
                    },
                  }}
                >
                  {highlighted ? (
                    <FlareIcon sx={{ fontSize: 14 }} />
                  ) : (
                    <FlareOutlinedIcon sx={{ fontSize: 14 }} />
                  )}
                  {highlightCount > 0 && <span>{highlightCount}</span>}
                </ButtonBase>
              </Tooltip>
            </Box>
          )}
        </Box>
        {item.source_id && item.prediction && (
          <ChocolateBetBar
            objId={item.source_id}
            prediction={item.prediction}
            onPredict={onPlacePrediction}
            onWithdraw={onWithdrawPrediction}
            compact
          />
        )}
      </Box>
      {item.source_id && item.thumbnail_url && (
        <MiniThumb
          sourceId={item.source_id}
          thumbnailUrl={item.thumbnail_url}
          blinkUrls={item.blink_urls}
          hovered={hovered}
        />
      )}
    </Box>
  );
};

const NewsFeed = () => {
  const { activeTeam } = useActiveTeam();
  const [mode, setMode] = useState<NewsFeedMode>("latest");
  const { data: items, isLoading } = useGetNewsFeedQuery(
    activeTeam || mode !== "latest"
      ? {
          ...(activeTeam ? { teamID: activeTeam.id } : {}),
          ...(mode !== "latest" ? { mode } : {}),
        }
      : undefined,
  );
  const { data: profile } = useGetProfileQuery();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const [highlightSource] = useHighlightSourceMutation();
  const [unhighlightSource] = useUnhighlightSourceMutation();
  const [addReaction] = useAddSourceReactionMutation();
  const [removeReaction] = useRemoveSourceReactionMutation();
  const [placePrediction] = usePlaceSourcePredictionMutation();
  const [withdrawPrediction] = useWithdrawSourcePredictionMutation();
  const { data: favoritesList } = useGetFavoritesQuery();
  const [addToFavorites] = useAddToFavoritesMutation();
  const [removeFromFavorites] = useRemoveFromFavoritesMutation();
  const favorites = useMemo(
    () => new Set(favoritesList ?? []),
    [favoritesList],
  );

  const storedPrefs: any = profile?.preferences?.["newsFeed"] || defaultPrefs;
  const newsFeedPrefs = {
    ...storedPrefs,
    categories: {
      ...defaultPrefs.categories,
      ...(storedPrefs.categories || {}),
    },
  };

  const handleToggleHighlight = (
    objId: string,
    currentlyHighlighted: boolean,
  ) => {
    if (currentlyHighlighted) {
      unhighlightSource(objId);
    } else {
      highlightSource(objId);
    }
  };

  const handleToggleFavorite = (objId: string, isFavorite: boolean) => {
    if (isFavorite) {
      removeFromFavorites(objId);
    } else {
      addToFavorites(objId);
    }
  };

  const handleToggleReaction = (
    objId: string,
    reaction: SourceReactionKind,
    reacted: boolean,
  ) => {
    if (reacted) {
      removeReaction({ objId, reaction });
    } else {
      addReaction({ objId, reaction });
    }
  };

  const handlePlacePrediction = (objId: string, prediction: string) => {
    placePrediction({ objId, prediction });
  };

  const handleWithdrawPrediction = (objId: string) => {
    withdrawPrediction(objId);
  };

  return (
    <WidgetCard
      title={
        <Link
          component={RouterLink}
          to={mode === "for_you" ? "/newsfeed?mode=for_you" : "/newsfeed"}
          color="inherit"
          underline="hover"
        >
          News feed
        </Link>
      }
      teamScoped
      actions={
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
          <Box
            sx={{
              display: "inline-flex",
              p: 0.25,
              borderRadius: 999,
              bgcolor: "action.hover",
            }}
          >
            {(
              [
                ["for_you", "For you"],
                ["latest", "Latest"],
              ] as const
            ).map(([value, label]) => (
              <ButtonBase
                key={value}
                data-testid={`widgetNewsFeedMode_${value}`}
                onClick={() => setMode(value)}
                sx={{
                  px: 1,
                  py: 0.25,
                  borderRadius: 999,
                  fontSize: "0.7rem",
                  fontWeight: mode === value ? 700 : 500,
                  color: mode === value ? "text.primary" : "text.secondary",
                  bgcolor: mode === value ? "background.paper" : "transparent",
                }}
              >
                {label}
              </ButtonBase>
            ))}
          </Box>
          <WidgetPrefsDialog
            initialValues={newsFeedPrefs}
            stateBranchName="newsFeed"
            title="News feed"
            onSubmit={updateUserPreferences}
          />
        </Box>
      }
    >
      {isLoading ? (
        <WidgetLoading />
      ) : !items?.length ? (
        <WidgetEmpty>Nothing new.</WidgetEmpty>
      ) : (
        items.map((item: any, idx: number) => (
          <NewsFeedItem
            key={`${item.type}-${item.author ?? ""}-${item.source_id ?? item.gcn?.dateobs ?? ""}-${item.gcn?.circular_id ?? ""}-${item.time}-${idx}`}
            item={item}
            isFavorite={Boolean(
              item.source_id && favorites.has(item.source_id),
            )}
            onToggleFavorite={handleToggleFavorite}
            onToggleHighlight={handleToggleHighlight}
            onToggleReaction={handleToggleReaction}
            onPlacePrediction={handlePlacePrediction}
            onWithdrawPrediction={handleWithdrawPrediction}
          />
        ))
      )}
    </WidgetCard>
  );
};

export default NewsFeed;
