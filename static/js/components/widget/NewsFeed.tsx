import { ReactNode, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Link as RouterLink } from "react-router-dom";

import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import UserAvatar, { getUserRealName } from "../user/UserAvatar";
import { rehypeEmoji } from "../comment/rehypeEmoji";
import {
  AstroNoteDetails,
  CircularLink,
  GcnDetails,
  GcnExtractionDetails,
  gcnLabel,
} from "../newsfeed/ExternalDetails";
import SegmentedControl from "../SegmentedControl";
import CutoutImage from "../thumbnail/CutoutImage";
import { isPlaceholder } from "../thumbnail/ThumbnailList";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import { NewsFeedMode, useGetNewsFeedQuery } from "../../ducks/newsFeed";
import { useActiveTeam } from "../../ducks/teams";
import { ClassificationPill } from "./SourceList";
import WidgetCard, { WidgetEmpty, muted } from "./WidgetCard";
import WidgetPrefsDialog from "./WidgetPrefsDialog";
import WidgetLoading from "./WidgetLoading";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const MODE_OPTIONS: readonly { value: NewsFeedMode; label: string }[] = [
  { value: "for_you", label: "For you" },
  { value: "latest", label: "Latest" },
];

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
          {actor} classified as{" "}
          <ClassificationPill>{item.classified_as}</ClassificationPill>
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
          New GCN event{" "}
          <EntityLink to={`/gcn_events/${item.gcn.dateobs}`}>
            {gcnLabel(item.gcn)}
          </EntityLink>
        </>
      );
    case "gcn_extraction":
      return (
        <>
          <CircularLink id={item.gcn.circular_id} /> on{" "}
          <EntityLink to={`/gcn_events/${item.gcn.dateobs}`}>
            {gcnLabel(item.gcn)}
          </EntityLink>
        </>
      );
    case "tns_astronote":
      return (
        <Link href={item.astronote.url} target="_blank" rel="noreferrer">
          AstroNote {item.astronote.astronote_id}
        </Link>
      );
    default:
      return item.message;
  }
};

const NewsFeedItem = ({ item }: { item: any }) => {
  const [failed, setFailed] = useState<string[]>([]);
  const time = dayjs.utc(`${item.time}Z`);
  const thumbnail = item.thumbnails?.find(
    (t: any) => !isPlaceholder(t.public_url) && !failed.includes(t.public_url),
  );
  const external = item.gcn ? "GCN" : item.astronote ? "TNS" : null;
  const avatar =
    external || !item.author_info ? (
      <Tooltip title={external ? "" : "New source"} arrow placement="top-start">
        <Avatar
          sx={{
            width: 32,
            height: 32,
            bgcolor: "primary.main",
            color: "primary.contrastText",
            fontSize: external ? "0.65rem" : "0.8rem",
            fontWeight: 600,
          }}
        >
          {external ?? "S"}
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
      sx={{
        display: "flex",
        alignItems: "flex-start",
        gap: 1.5,
        py: 1,
        px: 1,
        mx: -1,
        borderRadius: 2,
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
        {item.type === "gcn_event" && <GcnDetails gcn={item.gcn} />}
        {item.type === "gcn_extraction" && item.gcn && (
          <GcnExtractionDetails gcn={item.gcn} detail={item.message} />
        )}
        {item.astronote && <AstroNoteDetails astronote={item.astronote} />}
        {item.type === "comment" && (
          <Box
            sx={{
              typography: "body2",
              mt: 0.5,
              px: 1.25,
              py: 0.75,
              borderRadius: 1.5,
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
            <>
              <Link
                component={RouterLink}
                to={`/source/${item.source_id}`}
                sx={{ fontWeight: 600 }}
              >
                {item.source_id}
              </Link>
              {item.classification &&
                item.classification !== item.classified_as && (
                  <ClassificationPill>{item.classification}</ClassificationPill>
                )}
              {item.redshift != null && (
                <span>z = {Number(item.redshift.toFixed(4))}</span>
              )}
              <Box component="span" sx={{ color: muted(0.3) }}>
                ·
              </Box>
            </>
          )}
          <Tooltip
            title={`${time.format("YYYY-MM-DD HH:mm:ss")} UTC`}
            placement="top"
          >
            <span>{dayjs().to(time)}</span>
          </Tooltip>
          {item.reason && (
            <>
              <Box component="span" sx={{ color: muted(0.3) }}>
                ·
              </Box>
              <span>{item.reason}</span>
            </>
          )}
        </Box>
      </Box>
      {thumbnail && (
        <Link component={RouterLink} to={`/source/${item.source_id}`}>
          <CutoutImage
            key={thumbnail.public_url}
            thumbnail={thumbnail}
            alt={item.source_id}
            onFail={() => setFailed((urls) => [...urls, thumbnail.public_url])}
            sx={{
              display: "block",
              width: 44,
              height: 44,
              borderRadius: 1,
              objectFit: "cover",
            }}
          />
        </Link>
      )}
    </Box>
  );
};

const NewsFeed = () => {
  const { activeTeam } = useActiveTeam();
  const [mode, setMode] = useState<NewsFeedMode>("latest");
  const { data: items, isLoading } = useGetNewsFeedQuery(
    activeTeam || mode !== "latest"
      ? { teamID: activeTeam?.id ?? null, mode }
      : undefined,
  );
  const { data: profile } = useGetProfileQuery();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const storedPrefs: any = profile?.preferences?.["newsFeed"] || defaultPrefs;
  const newsFeedPrefs = {
    ...storedPrefs,
    categories: {
      ...defaultPrefs.categories,
      ...(storedPrefs.categories || {}),
    },
  };

  return (
    <WidgetCard
      title={
        <Link
          component={RouterLink}
          to="/newsfeed"
          color="inherit"
          underline="hover"
        >
          News feed
        </Link>
      }
      teamScoped
      actions={
        <>
          <SegmentedControl
            size="small"
            value={mode}
            options={MODE_OPTIONS}
            onChange={setMode}
          />
          <WidgetPrefsDialog
            initialValues={newsFeedPrefs}
            stateBranchName="newsFeed"
            title="News feed"
            onSubmit={updateUserPreferences}
          />
        </>
      }
    >
      {isLoading ? (
        <WidgetLoading />
      ) : !items?.length ? (
        <WidgetEmpty>Nothing new.</WidgetEmpty>
      ) : (
        items.map((item: any) => (
          <NewsFeedItem
            key={`${item.type}-${item.source_id}-${item.time}`}
            item={item}
          />
        ))
      )}
    </WidgetCard>
  );
};

export default NewsFeed;
