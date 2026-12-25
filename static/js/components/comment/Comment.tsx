import { useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { isMobile } from "react-device-detect";
import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Link from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import MoreHorizIcon from "@mui/icons-material/MoreHoriz";
import GroupIcon from "@mui/icons-material/Group";
import WarningAmberOutlinedIcon from "@mui/icons-material/WarningAmberOutlined";
import { alpha } from "@mui/material/styles";

import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import { useFetchSourceSpectraQuery } from "../../ducks/spectra";
import {
  useEditCommentMutation,
  useDeleteCommentMutation,
  useDeleteCommentOnSpectrumMutation,
} from "../../ducks/source";
import {
  useEditCommentOnGcnEventMutation,
  useDeleteCommentOnGcnEventMutation,
} from "../../ducks/gcnEvent";
import {
  useEditCommentOnShiftMutation,
  useDeleteCommentOnShiftMutation,
} from "../../ducks/shifts";
import {
  useEditCommentOnEarthquakeMutation,
  useDeleteCommentOnEarthquakeMutation,
} from "../../ducks/earthquake";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetProfileQuery } from "../../ducks/profile";
import { useGetStreamsQuery } from "../../ducks/streams";
import UserAvatar from "../user/UserAvatar";

import CommentAttachmentPreview from "./CommentAttachmentPreview";
import { bubbleSx } from "./chatStyles";
import CommentForm from "./CommentForm";
import { rehypeEmoji } from "./rehypeEmoji";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const LINK_REGEX = /(\[[^\]]*\]\([^)]*\)|<[^\s>]+>|(?:https?:\/\/|www\.)\S+)/g;
const MENTION_REGEX = /(?<!\w)([@#])([\w-@]+)/g;

export const highlightMentions = (text: string) =>
  text
    .split(LINK_REGEX)
    .map((chunk, index) =>
      index % 2 ? chunk : chunk.replace(MENTION_REGEX, "***$1$2***"),
    )
    .join("");

export const markdownLink = ({ node, children, ...props }: any) => (
  <Link
    {...props}
    target="_blank"
    rel="noopener noreferrer"
    onClick={(event: any) => event.stopPropagation()}
    sx={{ overflowWrap: "anywhere" }}
  >
    {children}
  </Link>
);

interface CommentProps {
  resourceType?: string;
  objID?: string | null;
  linkedObjID?: string | null;
  gcnEventID?: number | null;
  earthquakeID?: string | null;
  id?: any;
  author?: Record<string, any>;
  created_at?: string | null;
  text?: string | null;
  attachment_name?: string | null;
  groups?: { name: string; [key: string]: any }[];
  stream_ids?: number[] | null;
  hidden_stream_ids?: number[] | null;
  spectrum_id?: string | null;
  bot?: boolean;
  hoverID?: number | null;
  shiftID?: number | null;
  compact?: boolean;
  versionSwitch?: ReactNode;
  sync_marker?: string | null;
  provenance?: {
    trace_id?: string;
    status?: string;
    stale_reason?: string | null;
  } | null;
}

// Marker format: "<sender_url>|<author>|<kind>|<local_id>"
const parseSyncMarker = (
  marker?: string | null,
): { senderUrl: string; author: string } | null => {
  if (!marker) return null;
  const parts = marker.split("|");
  if (parts.length !== 4) return null;
  return { senderUrl: parts[0]!, author: parts[1]! };
};

const Comment = ({
  resourceType = "sources",
  objID = null,
  linkedObjID = null,
  gcnEventID = null,
  earthquakeID = null,
  id = null,
  author = {},
  created_at = null,
  text = null,
  attachment_name = null,
  groups = [],
  stream_ids = null,
  hidden_stream_ids = null,
  spectrum_id = null,
  bot = false,
  hoverID = null,
  shiftID = null,
  compact = false,
  versionSwitch = null,
  sync_marker = null,
  provenance = null,
}: CommentProps) => {
  const syncOrigin = parseSyncMarker(sync_marker);
  const [editing, setEditing] = useState(false);
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);
  const { data: streams } = useGetStreamsQuery(undefined, {
    skip: !stream_ids?.length && !hidden_stream_ids?.length,
  });
  const config = useGetConfigQuery().data as any;
  const myId = useGetProfileQuery().data?.id;
  const mine = author["id"] != null && author["id"] === myId;
  const { data: spectra } = useFetchSourceSpectraQuery(
    { id: objID as string },
    { skip: !objID || !spectrum_id },
  );
  const [editCommentMutation] = useEditCommentMutation();
  const [editCommentOnGcnEvent] = useEditCommentOnGcnEventMutation();
  const [editCommentOnShift] = useEditCommentOnShiftMutation();
  const [editCommentOnEarthquake] = useEditCommentOnEarthquakeMutation();
  const [deleteCommentMutation] = useDeleteCommentMutation();
  const [deleteCommentOnSpectrum] = useDeleteCommentOnSpectrumMutation();
  const [deleteCommentOnGcnEvent] = useDeleteCommentOnGcnEventMutation();
  const [deleteCommentOnShift] = useDeleteCommentOnShiftMutation();
  const [deleteCommentOnEarthquake] = useDeleteCommentOnEarthquakeMutation();

  const showActions = (isMobile || hoverID === id) && !editing;

  const editComment = (formData: any) => {
    switch (resourceType) {
      case "sources":
        editCommentMutation({
          commentID: id,
          formData: { ...formData, obj_id: objID },
        });
        break;
      case "spectra":
        editCommentMutation({
          commentID: id,
          formData: { ...formData, spectrum_id },
        });
        break;
      case "gcn_event":
        editCommentOnGcnEvent({
          commentID: id,
          gcnEventID: gcnEventID!,
          formData,
        });
        break;
      case "shift":
        editCommentOnShift({
          commentID: id,
          formData: { ...formData, shift_id: shiftID },
        });
        break;
      case "earthquake":
        editCommentOnEarthquake({
          commentID: id,
          earthquakeID: earthquakeID!,
          formData,
        });
        break;
      default:
        break;
    }
  };

  const deleteComment = () => {
    switch (resourceType) {
      case "sources":
        deleteCommentMutation({ sourceID: objID!, commentID: id });
        break;
      case "spectra":
        deleteCommentOnSpectrum({ spectrumID: spectrum_id!, commentID: id });
        break;
      case "gcn_event":
        deleteCommentOnGcnEvent({ gcnEventID: gcnEventID!, commentID: id });
        break;
      case "shift":
        deleteCommentOnShift({ shiftID: shiftID!, commentID: id });
        break;
      case "earthquake":
        deleteCommentOnEarthquake({
          earthquakeID: earthquakeID!,
          commentID: id,
        });
        break;
      default:
        break;
    }
  };

  const renderCommentText = () => {
    const formattedText = highlightMentions(text ?? "");

    if (spectrum_id && objID && spectra && resourceType === "sources") {
      const spectrum = spectra.find((spec: any) => spec.id === spectrum_id);
      if (!spectrum) {
        return formattedText;
      }
      const dayFraction =
        (parseFloat(spectrum.observed_at.substring(11, 13)) / 24) * 10;
      return `**Spectrum ${spectrum.observed_at.substring(
        2,
        10,
      )}.${dayFraction.toFixed(0)}** ${formattedText}`;
    }

    return formattedText;
  };

  const streamNames = (ids: number[]) =>
    ids
      .map(
        (streamID) =>
          streams?.find((stream) => stream.id === streamID)?.name ??
          `stream ${streamID}`,
      )
      .join(", ");

  const visibility = [
    groups?.some((group) => group.name === config?.publicGroupName)
      ? null
      : groups?.map((group) => group.name)?.join(", "),
    stream_ids?.length ? `Visible to ${streamNames(stream_ids)}` : null,
    hidden_stream_ids?.length
      ? `Visible to users without ${streamNames(hidden_stream_ids)}`
      : null,
  ].filter(Boolean) as string[];

  const avatar = (
    <UserAvatar
      size={compact ? 18 : 28}
      userId={author["id"]}
      firstName={author["first_name"]}
      lastName={author["last_name"]}
      username={author["username"]}
      gravatarUrl={author["gravatar_url"]}
      isBot={author?.["is_bot"] || false}
    />
  );

  return (
    <>
      {!compact && (
        <Box sx={{ flexShrink: 0, paddingTop: "0.125rem" }}>{avatar}</Box>
      )}
      <Box
        sx={{
          display: "flex",
          flexDirection: "column",
          alignItems: "flex-start",
          gap: "0.2rem",
          flex: 1,
          minWidth: 0,
        }}
      >
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            gap: "0.4rem",
            alignSelf: "stretch",
            minHeight: "1.5rem",
          }}
        >
          {compact && avatar}
          <Box
            component="span"
            sx={{
              fontSize: "0.8rem",
              fontWeight: 600,
              whiteSpace: "nowrap",
              color: bot ? "text.secondary" : "text.primary",
            }}
          >
            {syncOrigin ? (
              <Tooltip title={`Sync copy from ${syncOrigin.senderUrl}`}>
                <Box component="span">
                  {syncOrigin.author} @ {syncOrigin.senderUrl}
                </Box>
              </Tooltip>
            ) : bot ? (
              `Bot message (${author["username"]})`
            ) : author["id"] ? (
              <Link
                component={RouterLink}
                to={`/user/${author["id"]}`}
                underline="hover"
                sx={{ color: "inherit" }}
              >
                {author["username"]}
              </Link>
            ) : (
              author["username"]
            )}
          </Box>
          <Box
            component="span"
            sx={{
              fontSize: "0.75rem",
              color: "text.secondary",
              whiteSpace: "nowrap",
            }}
          >
            {dayjs().to(dayjs.utc(`${created_at}Z`))}
          </Box>
          {linkedObjID && (
            <Tooltip title={`From linked source ${linkedObjID}`}>
              <Box
                component="span"
                sx={{
                  fontSize: "0.75rem",
                  color: "text.secondary",
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  minWidth: 0,
                }}
              >
                on{" "}
                <Link
                  component={RouterLink}
                  to={`/source/${linkedObjID}`}
                  underline="hover"
                  sx={{ fontWeight: 600 }}
                >
                  {linkedObjID}
                </Link>
              </Box>
            </Tooltip>
          )}
          {visibility.length > 0 && (
            <Tooltip
              title={visibility.map((line) => (
                <div key={line}>{line}</div>
              ))}
            >
              <GroupIcon sx={{ fontSize: "1rem", color: "text.secondary" }} />
            </Tooltip>
          )}
          {provenance?.status === "stale" && (
            <Tooltip
              title={
                provenance.stale_reason ||
                "Upstream data changed after this comment was generated."
              }
            >
              <Box
                component="span"
                sx={(theme) => ({
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "0.2rem",
                  px: 0.65,
                  py: 0.1,
                  borderRadius: "999px",
                  fontSize: "0.7rem",
                  fontWeight: 600,
                  whiteSpace: "nowrap",
                  bgcolor: alpha(theme.palette.warning.main, 0.14),
                  color:
                    theme.palette.mode === "dark"
                      ? theme.palette.warning.light
                      : theme.palette.warning.dark,
                })}
              >
                <WarningAmberOutlinedIcon sx={{ fontSize: "0.8rem" }} />
                Stale
              </Box>
            </Tooltip>
          )}
          {versionSwitch}
          <Box
            sx={{
              marginLeft: "auto",
              visibility: showActions || menuAnchor ? "visible" : "hidden",
            }}
          >
            <IconButton
              size="small"
              aria-label="Comment actions"
              name={`commentActionsButton${id}`}
              onClick={(event) => setMenuAnchor(event.currentTarget)}
              sx={{ padding: "0.2rem", color: "text.secondary" }}
            >
              <MoreHorizIcon fontSize="inherit" />
            </IconButton>
            <Menu
              anchorEl={menuAnchor}
              open={Boolean(menuAnchor)}
              onClose={() => setMenuAnchor(null)}
              anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
              transformOrigin={{ vertical: "top", horizontal: "right" }}
            >
              <MenuItem
                dense
                onClick={() => {
                  setMenuAnchor(null);
                  setEditing(true);
                }}
              >
                Edit
              </MenuItem>
              <MenuItem
                dense
                {...({ name: `deleteCommentButton${id}` } as any)}
                onClick={() => {
                  setMenuAnchor(null);
                  deleteComment();
                }}
                sx={{ color: "error.main" }}
              >
                Delete
              </MenuItem>
            </Menu>
          </Box>
        </Box>
        {editing ? (
          <Box sx={{ alignSelf: "stretch" }}>
            <CommentForm
              editComment={editComment}
              commentText={text ?? ""}
              attachmentName={attachment_name ?? ""}
              onClose={() => setEditing(false)}
            />
            <Typography variant="caption" color="text.secondary">
              Enter to save, Escape to cancel
            </Typography>
          </Box>
        ) : (
          <Box
            {...({
              name: `commentDiv${(spectrum_id ? "Spectrum" : "Source") + id}`,
            } as any)}
            sx={(theme) => ({
              maxWidth: "min(100%, 40rem)",
              fontSize: bot ? "0.8rem" : "0.875rem",
              lineHeight: 1.5,
              overflowWrap: "anywhere",
              color: bot ? "text.secondary" : "text.primary",
              "& p": { margin: 0 },
              "& p + p": { marginTop: "0.4em" },
              "& pre": { whiteSpace: "pre-wrap" },
              ...(!bot && bubbleSx(theme, mine)),
            })}
          >
            <ReactMarkdown
              className="commentMessage"
              remarkPlugins={[[remarkGfm, { singleTilde: false }]]}
              rehypePlugins={[rehypeEmoji]}
              components={{ a: markdownLink }}
            >
              {renderCommentText()}
            </ReactMarkdown>
          </Box>
        )}
        <span>
          {attachment_name &&
            (resourceType === "sources" || resourceType === "spectra") && (
              <CommentAttachmentPreview
                filename={attachment_name}
                objectID={spectrum_id || objID}
                commentId={id}
                resourceType={spectrum_id ? "spectra" : "sources"}
              />
            )}
          {attachment_name && resourceType === "gcn_event" && (
            <CommentAttachmentPreview
              filename={attachment_name}
              gcnEventID={gcnEventID}
              commentId={id}
              resourceType="gcn_event"
            />
          )}
          {attachment_name && resourceType === "shift" && (
            <CommentAttachmentPreview
              filename={attachment_name}
              shiftID={shiftID}
              commentId={id}
              resourceType="shift"
            />
          )}
          {attachment_name && resourceType === "earthquake" && (
            <CommentAttachmentPreview
              filename={attachment_name}
              earthquakeID={earthquakeID}
              commentId={id}
              resourceType="earthquake"
            />
          )}
        </span>
      </Box>
    </>
  );
};

export default Comment;
