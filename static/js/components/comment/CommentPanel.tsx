import {
  KeyboardEvent,
  PointerEvent,
  Suspense,
  lazy,
  useEffect,
  useRef,
  useState,
} from "react";
import { useLocation } from "react-router-dom";
import AddIcon from "@mui/icons-material/Add";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import ChatIcon from "@mui/icons-material/Chat";
import CloseIcon from "@mui/icons-material/Close";
import PictureInPictureAltIcon from "@mui/icons-material/PictureInPictureAlt";
import VerticalSplitIcon from "@mui/icons-material/VerticalSplit";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Fab from "@mui/material/Fab";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import useMediaQuery from "@mui/material/useMediaQuery";
import type { Theme } from "@mui/material/styles";
import { alpha } from "@mui/material/styles";
import { skipToken } from "@reduxjs/toolkit/query";
import dayjs from "dayjs";

import type { ChatSpace } from "../../contexts/CommentPanelContext";
import { useCommentPanel } from "../../contexts/CommentPanelContext";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetProfileQuery } from "../../ducks/profile";
import {
  useDeleteAssistantConversationMutation,
  useGetAssistantConversationsQuery,
  useRenameAssistantConversationMutation,
} from "../../ducks/assistant";
import {
  useDeleteConversationMutation,
  useGetConversationsQuery,
  useGetSourceQuery,
} from "../../ducks/source";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import { INTERESTED_CHANNEL, MAIN_CHANNEL } from "./channels";
import { pillTabsSx } from "./chatStyles";

const CommentThread = lazy(() => import("./CommentThread"));
const AssistantThread = lazy(() => import("./AssistantThread"));

const LINKED_TAB = "linked:";

const centeredSx = {
  display: "flex",
  height: "100%",
  alignItems: "center",
  justifyContent: "center",
} as const;

const spaceTabsSx = (theme: Theme) => ({
  minHeight: 0,
  padding: "3px",
  borderRadius: "999px",
  backgroundColor: alpha(theme.palette.text.primary, 0.06),
  "& .MuiTabs-indicator": { display: "none" },
  "& .MuiTab-root": {
    minHeight: 0,
    minWidth: 0,
    padding: "0.25rem 0.85rem",
    borderRadius: "999px",
    fontSize: "0.8rem",
    fontWeight: 600,
    textTransform: "none",
    color: theme.palette.text.secondary,
  },
  "& .MuiTab-root.Mui-selected": {
    color: theme.palette.text.primary,
    backgroundColor: theme.palette.background.paper,
    boxShadow: "0 1px 3px rgba(0, 0, 0, 0.15)",
  },
});

const FAB_SIZE = 48;
const PANEL_WIDTH = 416;
const PANEL_MIN_HEIGHT = 336;
const EDGE = 16;
const DEFAULT_FAB = { right: EDGE, bottom: EDGE };
// On the home dashboard, sit beside the fixed bottom-right layout reset button.
const HOME_DEFAULT_FAB = { right: 72, bottom: EDGE };
const FAB_POSITION_KEY = "chatFabPosition";

const clampFab = ({ right, bottom }: { right: number; bottom: number }) => ({
  right: Math.min(Math.max(right, EDGE), window.innerWidth - FAB_SIZE - EDGE),
  bottom: Math.min(
    Math.max(bottom, EDGE),
    window.innerHeight - FAB_SIZE - EDGE,
  ),
});

// Clamped in CSS, not only on drag: the window can shrink after the last drag.
const pin = (offset: number, axis: "vw" | "vh", size: number) =>
  `clamp(${EDGE}px, ${offset}px, calc(100${axis} - ${size + EDGE}px))`;

interface CommentPanelProps {
  inline?: boolean;
}

const CommentPanel = ({ inline = false }: CommentPanelProps) => {
  const {
    target,
    inline: commentsInline,
    toggleInline,
    open,
    setOpen,
    space,
    setSpace,
    channel,
    setChannel,
    assistantChannel,
    setAssistantChannel,
  } = useCommentPanel();
  const assistantEnabled =
    useGetConfigQuery().data?.["assistantEnabled"] === true;
  const userId = useGetProfileQuery().data?.id;
  const [newChannel, setNewChannel] = useState<string | null>(null);
  const [added, setAdded] = useState<Record<ChatSpace, string[]>>({
    comments: [],
    assistant: [],
  });
  const [renaming, setRenaming] = useState<{ from: string; to: string } | null>(
    null,
  );
  const [channelToDelete, setChannelToDelete] = useState<string | null>(null);
  const [mergeLinked, setMergeLinked] = useState(false);
  const { pathname } = useLocation();
  const downSm = useMediaQuery((theme: any) => theme.breakpoints.down("sm"));
  const [customFab, setCustomFab] = useState<{
    right: number;
    bottom: number;
  } | null>(() => {
    const [right = NaN, bottom = NaN] = (
      window.localStorage.getItem(FAB_POSITION_KEY) ?? ""
    )
      .split(",")
      .map(Number);
    return Number.isFinite(right) && Number.isFinite(bottom)
      ? clampFab({ right, bottom })
      : null;
  });
  const fab = customFab ?? (pathname === "/" ? HOME_DEFAULT_FAB : DEFAULT_FAB);
  const dragFrom = useRef<{
    x: number;
    y: number;
    right: number;
    bottom: number;
  } | null>(null);
  const dragged = useRef(false);

  const hasComments = target?.type === "source" || target?.type === "gcn_event";
  const showComments =
    hasComments &&
    (inline ||
      !commentsInline ||
      target.type !== "source" ||
      target.origin === "scanning");
  const showAssistant = !inline && assistantEnabled;
  const isComments = showComments && (space === "comments" || !showAssistant);
  const activeSpace: ChatSpace = isComments ? "comments" : "assistant";
  const visible = inline || open;

  const { data: openedChannels = [] } = useGetConversationsQuery(
    target?.type === "source" && isComments && visible ? target.id : skipToken,
  );
  const { data: assistantConversations = [], isSuccess: chatsLoaded } =
    useGetAssistantConversationsQuery(undefined, {
      skip: !assistantEnabled || !visible,
    });
  const [deleteConversation] = useDeleteConversationMutation();
  const [deleteAssistantConversation] =
    useDeleteAssistantConversationMutation();
  const [renameAssistantConversation] =
    useRenameAssistantConversationMutation();

  const { data: targetSource } = useGetSourceQuery(
    target?.type === "source" && isComments && visible ? target.id : skipToken,
  );
  const linkedIDs: string[] =
    target?.type === "source"
      ? [
          ...new Set<string>(
            ((targetSource as any)?.comments ?? [])
              .map((comment: any) => comment.obj_id)
              .filter((id: string) => id && id !== target.id),
          ),
        ]
      : [];

  const hasInterested =
    openedChannels.includes(INTERESTED_CHANNEL) ||
    channel === INTERESTED_CHANNEL;

  const commentChannels =
    target?.type === "source"
      ? [
          MAIN_CHANNEL,
          ...(mergeLinked ? [] : linkedIDs.map((id) => `${LINKED_TAB}${id}`)),
          ...(hasInterested ? [INTERESTED_CHANNEL] : []),
          ...new Set(
            [...openedChannels, ...added.comments].filter(
              (name) => name !== MAIN_CHANNEL && name !== INTERESTED_CHANNEL,
            ),
          ),
        ]
      : [MAIN_CHANNEL];
  const chats = [...new Set([...assistantConversations, ...added.assistant])];

  // Opened once per user, so deleting the last chat stays final.
  const seeded =
    !inline &&
    chatsLoaded &&
    userId !== undefined &&
    assistantConversations.length === 0;
  useEffect(() => {
    if (!seeded) return;
    const key = `assistantChatSeeded:${userId}`;
    if (window.localStorage.getItem(key) === "true") return;
    window.localStorage.setItem(key, "true");
    setAdded((current) => ({
      ...current,
      assistant: [...current.assistant, "Chat 1"],
    }));
  }, [seeded, userId]);

  const channels = isComments ? commentChannels : chats;
  const activeChannel = isComments
    ? commentChannels.includes(channel)
      ? channel
      : MAIN_CHANNEL
    : assistantChannel && chats.includes(assistantChannel)
      ? assistantChannel
      : chats[0];

  const linkedTab =
    isComments && activeChannel?.startsWith(LINKED_TAB)
      ? activeChannel.slice(LINKED_TAB.length)
      : null;

  const selectChannel = (name: string | null) => {
    if (isComments) {
      setChannel(name ?? MAIN_CHANNEL);
    } else {
      setAssistantChannel(name);
    }
  };

  const addConversation = () => {
    if (isComments) {
      setNewChannel("");
      return;
    }
    let index = 1;
    while (chats.includes(`Chat ${index}`)) index += 1;
    const name = `Chat ${index}`;
    setAdded({ ...added, assistant: [...added.assistant, name] });
    setAssistantChannel(name);
  };

  const createChannel = () => {
    const name = newChannel?.trim();
    if (name) {
      setAdded({ ...added, comments: [...added.comments, name] });
      setChannel(name);
    }
    setNewChannel(null);
  };

  const onNewChannelKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Enter") createChannel();
    if (event.key === "Escape") setNewChannel(null);
  };

  const commitRename = () => {
    if (!renaming) return;
    const { from, to } = renaming;
    const name = to.trim();
    setRenaming(null);
    if (!name || name === from || chats.includes(name)) return;
    setAdded({
      ...added,
      assistant: [...added.assistant.filter((other) => other !== from), name],
    });
    if (activeChannel === from) setAssistantChannel(name);
    if (assistantConversations.includes(from)) {
      renameAssistantConversation({ channel: from, name });
    }
  };

  const onRenameKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Enter") commitRename();
    if (event.key === "Escape") setRenaming(null);
  };

  const forgetChannel = (name: string) => {
    const fallback = channels.filter((other) => other !== name)[0];
    setAdded({
      ...added,
      [activeSpace]: added[activeSpace].filter((other) => other !== name),
    });
    if (activeChannel === name) selectChannel(fallback ?? null);
  };

  const removeChannel = (name: string) => {
    const stored = isComments
      ? target?.type === "source" && openedChannels.includes(name)
      : assistantConversations.includes(name);
    if (stored) {
      setChannelToDelete(name);
    } else {
      forgetChannel(name);
    }
  };

  const confirmRemoveChannel = () => {
    if (!channelToDelete) return;
    const name = channelToDelete;
    setChannelToDelete(null);
    const removal = isComments
      ? target?.type === "source" &&
        deleteConversation({ obj_id: target.id, channel: name })
      : deleteAssistantConversation(name);
    if (!removal) return;
    removal
      .unwrap()
      .then(() => forgetChannel(name))
      .catch(() => {});
  };

  const inlineToggle =
    isComments && target?.type === "source" && target.origin !== "scanning" ? (
      <Tooltip title={inline ? "Detach the panel" : "Display in the page"}>
        <IconButton size="small" onClick={toggleInline}>
          {inline ? (
            <PictureInPictureAltIcon fontSize="small" />
          ) : (
            <VerticalSplitIcon fontSize="small" />
          )}
        </IconButton>
      </Tooltip>
    ) : null;

  const targetLabel = !target
    ? null
    : target.type === "source"
      ? target.id
      : target.type === "filter"
        ? `filter ${target.id}`
        : dayjs(target.dateobs).format("YYMMDD HH:mm:ss");

  if (!showComments && !showAssistant) return null;

  const bothSpaces = showComments && showAssistant;
  const headerRow = !inline && (bothSpaces || !isComments);

  const startDrag = (event: PointerEvent<HTMLElement>) => {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    dragFrom.current = { x: event.clientX, y: event.clientY, ...fab };
    dragged.current = false;
  };

  const moveDrag = (event: PointerEvent<HTMLElement>) => {
    const from = dragFrom.current;
    if (!from) return;
    const dx = from.x - event.clientX;
    const dy = from.y - event.clientY;
    if (!dragged.current && Math.abs(dx) + Math.abs(dy) < 5) return;
    dragged.current = true;
    setCustomFab(
      clampFab({ right: from.right + dx, bottom: from.bottom + dy }),
    );
  };

  const endDrag = () => {
    dragFrom.current = null;
    if (dragged.current && customFab)
      window.localStorage.setItem(
        FAB_POSITION_KEY,
        `${customFab.right},${customFab.bottom}`,
      );
  };

  const fabRight = pin(fab.right, "vw", FAB_SIZE);
  const fabBottom = pin(fab.bottom, "vh", FAB_SIZE);
  const panelRight = pin(fab.right, "vw", PANEL_WIDTH);
  const panelBottom = pin(fab.bottom + FAB_SIZE + 8, "vh", PANEL_MIN_HEIGHT);

  const panel = (
    <Paper
      elevation={inline ? 1 : 8}
      data-testid={isComments ? "source-chat" : undefined}
      sx={(theme) => ({
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        ...(inline
          ? { maxHeight: "60vh" }
          : {
              position: "fixed",
              right: panelRight,
              bottom: panelBottom,
              zIndex: theme.zIndex.drawer,
              borderRadius: "16px",
              border: `1px solid ${theme.palette.divider}`,
              width: "26rem",
              maxWidth: "calc(100vw - 3rem)",
              height: "70vh",
              maxHeight: `calc(100vh - ${panelBottom} - 1rem)`,
              [theme.breakpoints.down("sm")]: {
                inset: 0,
                width: "100%",
                maxWidth: "100%",
                height: "100%",
                maxHeight: "100%",
                borderRadius: 0,
                border: 0,
              },
            }),
      })}
    >
      {headerRow && (
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            padding: "0.625rem 0.5rem 0.25rem 0.875rem",
          }}
        >
          {bothSpaces ? (
            <Tabs
              value={activeSpace}
              onChange={(_, value) => setSpace(value)}
              sx={spaceTabsSx}
            >
              <Tab disableRipple value="comments" label="Comments" />
              <Tab disableRipple value="assistant" label="Assistant" />
            </Tabs>
          ) : (
            <Typography noWrap sx={{ fontSize: "1rem", fontWeight: 600 }}>
              Assistant
            </Typography>
          )}
          <Box sx={{ marginLeft: "auto", flexShrink: 0 }}>
            {inlineToggle}
            <IconButton
              size="small"
              aria-label="Close"
              onClick={() => setOpen(false)}
            >
              <CloseIcon fontSize="small" />
            </IconButton>
          </Box>
        </Box>
      )}
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: "0.25rem",
          padding: "0.5rem 0.25rem 0.5rem 0.75rem",
          borderBottom: 1,
          borderColor: "divider",
        }}
      >
        <Tabs
          value={activeChannel ?? false}
          onChange={(_, value) => selectChannel(value)}
          variant="scrollable"
          scrollButtons="auto"
          sx={pillTabsSx}
        >
          {channels.map((name) => {
            const linked = isComments && name.startsWith(LINKED_TAB);
            const label = linked
              ? name.slice(LINKED_TAB.length)
              : isComments && name === MAIN_CHANNEL && targetLabel
                ? targetLabel
                : name;
            const closable =
              !isComments ||
              (name !== MAIN_CHANNEL && name !== INTERESTED_CHANNEL && !linked);
            return (
              <Tab
                key={name}
                value={name}
                disableRipple={renaming?.from === name}
                label={
                  renaming?.from === name ? (
                    <TextField
                      autoFocus
                      size="small"
                      variant="standard"
                      value={renaming.to}
                      onChange={(event) =>
                        setRenaming({ from: name, to: event.target.value })
                      }
                      onKeyDown={onRenameKeyDown}
                      onBlur={commitRename}
                      onMouseDown={(event) => event.stopPropagation()}
                      onClick={(event) => event.stopPropagation()}
                    />
                  ) : (
                    <Box
                      component="span"
                      sx={{
                        display: "flex",
                        alignItems: "center",
                        gap: "0.25rem",
                      }}
                      onDoubleClick={
                        isComments
                          ? undefined
                          : () => setRenaming({ from: name, to: name })
                      }
                    >
                      <Box
                        component="span"
                        title={label}
                        sx={{
                          maxWidth: "8rem",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {label}
                      </Box>
                      {closable && (
                        <CloseIcon
                          fontSize="inherit"
                          sx={{
                            visibility: "hidden",
                            ".MuiTab-root:hover &": { visibility: "visible" },
                            "&:hover": { color: "error.main" },
                          }}
                          onClick={(event) => {
                            event.stopPropagation();
                            removeChannel(name);
                          }}
                        />
                      )}
                    </Box>
                  )
                }
              />
            );
          })}
        </Tabs>
        {(!isComments || target?.type === "source") &&
          (newChannel === null ? (
            <Tooltip title={isComments ? "New conversation" : "New chat"}>
              <IconButton size="small" onClick={addConversation}>
                <AddIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          ) : (
            <TextField
              autoFocus
              size="small"
              variant="standard"
              placeholder="Conversation name"
              value={newChannel}
              onChange={(event) => setNewChannel(event.target.value)}
              onKeyDown={onNewChannelKeyDown}
              onBlur={createChannel}
            />
          ))}
        {!headerRow && (
          <Box
            sx={{ marginLeft: "auto", paddingRight: "0.25rem", flexShrink: 0 }}
          >
            {inlineToggle}
            {!inline && (
              <IconButton
                size="small"
                aria-label="Close"
                onClick={() => setOpen(false)}
              >
                <CloseIcon fontSize="small" />
              </IconButton>
            )}
          </Box>
        )}
      </Box>
      <Box
        sx={{
          flexGrow: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
        }}
      >
        <Suspense
          fallback={
            <Box sx={centeredSx}>
              <CircularProgress />
            </Box>
          }
        >
          {!isComments ? (
            activeChannel ? (
              <AssistantThread
                key={activeChannel}
                channel={activeChannel}
                target={target}
              />
            ) : (
              <Box
                sx={{
                  ...centeredSx,
                  fontSize: "0.8rem",
                  color: "text.secondary",
                }}
              >
                No chat yet. Start one with the + above.
              </Box>
            )
          ) : target?.type === "source" ? (
            <CommentThread
              key={activeChannel}
              objID={target.id}
              channel={
                activeChannel === MAIN_CHANNEL || linkedTab
                  ? undefined
                  : activeChannel
              }
              sourceFilter={
                linkedTab ??
                (activeChannel === MAIN_CHANNEL &&
                linkedIDs.length > 0 &&
                !mergeLinked
                  ? target.id
                  : undefined)
              }
              mergeLinked={mergeLinked}
              onMergeLinkedChange={
                linkedIDs.length > 0 ? setMergeLinked : undefined
              }
              origin={target.origin}
              pinned={activeChannel === INTERESTED_CHANNEL}
            />
          ) : (
            target && (
              <CommentThread
                resourceType="gcn_event"
                gcnEventID={target.id}
                gcnEventDateobs={target.dateobs}
              />
            )
          )}
        </Suspense>
      </Box>
      <ConfirmDeletionDialog
        dialogOpen={channelToDelete !== null}
        closeDialog={() => setChannelToDelete(null)}
        deleteFunction={confirmRemoveChannel}
        resourceName={`conversation "${channelToDelete}" and everything in it`}
      />
    </Paper>
  );

  if (inline) return panel;

  const fabLabel = bothSpaces
    ? "Comments and assistant"
    : showAssistant
      ? "Assistant"
      : "Comments";

  return (
    <>
      {!(downSm && open) && (
        <Tooltip title={fabLabel} placement="left">
          <Fab
            color="primary"
            size="medium"
            aria-label={fabLabel}
            onClick={() => {
              if (!dragged.current) setOpen(!open);
              dragged.current = false;
            }}
            onPointerDown={startDrag}
            onPointerMove={moveDrag}
            onPointerUp={endDrag}
            onPointerCancel={endDrag}
            data-testid="source-chat-button"
            sx={{
              position: "fixed",
              right: fabRight,
              bottom: fabBottom,
              zIndex: "drawer",
              cursor: "grab",
              touchAction: "none",
            }}
          >
            {open ? (
              <CloseIcon />
            ) : bothSpaces ? (
              <Box
                component="span"
                sx={{ position: "relative", width: "1.5rem", height: "1.5rem" }}
              >
                <ChatIcon
                  sx={{
                    position: "absolute",
                    top: -3,
                    left: -3,
                    clipPath: "polygon(0 0, 0 110%, 110% 0)",
                  }}
                />
                <AutoAwesomeIcon
                  sx={{
                    position: "absolute",
                    top: 3,
                    left: 3,
                    clipPath: "polygon(100% 100%, -10% 100%, 100% -10%)",
                  }}
                />
                <Box
                  component="span"
                  sx={{
                    position: "absolute",
                    top: "50%",
                    left: "50%",
                    width: "141%",
                    height: "5%",
                    backgroundColor: "currentColor",
                    transform: "translate(-50%, -50%) rotate(-45deg)",
                  }}
                />
              </Box>
            ) : showAssistant ? (
              <AutoAwesomeIcon />
            ) : (
              <ChatIcon />
            )}
          </Fab>
        </Tooltip>
      )}
      {open && panel}
    </>
  );
};

export default CommentPanel;
