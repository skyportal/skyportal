import { KeyboardEvent, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";

import ArrowUpwardIcon from "@mui/icons-material/ArrowUpward";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import MenuItem from "@mui/material/MenuItem";
import Popover from "@mui/material/Popover";
import Select from "@mui/material/Select";
import Tooltip from "@mui/material/Tooltip";
import { alpha, useTheme } from "@mui/material/styles";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { CommentTarget } from "../../contexts/CommentPanelContext";
import { useNotebookBridge } from "../../contexts/NotebookBridgeContext";
import {
  AssistantUsage,
  isFilterProposal,
  useAskAssistantMutation,
  useGetAssistantConversationQuery,
  useGetAssistantUsageQuery,
} from "../../ducks/assistant";
import AssistantAnalysisProposal from "./AssistantAnalysisProposal";
import AssistantFilterProposal from "./AssistantFilterProposal";
import AssistantNotebookProposal from "./AssistantNotebookProposal";
import AssistantSourceSave from "./AssistantSourceSave";
import AssistantToolTrace from "./AssistantToolTrace";
import { bubbleSx, composerSx, markdownSx, sendButtonSx } from "./chatStyles";

const MAIN_COLOR = "#6f58b8";
const FALLBACK_COLOR = "#ab873f";

const pillSx = {
  fontSize: "0.7rem",
  fontWeight: 600,
  lineHeight: 1.7,
  borderRadius: "999px",
  padding: "0 0.5rem",
  whiteSpace: "nowrap",
} as const;

const labelSx = {
  display: "flex",
  alignItems: "center",
  gap: "0.35rem",
  marginBottom: "0.3rem",
  fontSize: "0.75rem",
  fontWeight: 600,
  color: "text.secondary",
} as const;

const SUGGESTIONS: Record<CommentTarget["type"] | "none", string[]> = {
  source: ["Summarize this source", "Describe its light curve"],
  filter: ["Explain this filter", "How many alerts pass it?"],
  gcn_event: ["Summarize this event", "Best candidates so far"],
  none: ["What can you do?", "My latest saved sources"],
};

interface ModelDotProps {
  model: string;
  main: string | null | undefined;
}

const ModelDot = ({ model, main }: ModelDotProps) => (
  <Tooltip
    title={model === main ? model : `${model} (fallback)`}
    placement="top"
    enterDelay={0}
    disableInteractive
  >
    <Box
      component="span"
      sx={{
        display: "inline-block",
        width: "0.4rem",
        height: "0.4rem",
        borderRadius: "50%",
        backgroundColor: model === main ? MAIN_COLOR : FALLBACK_COLOR,
      }}
    />
  </Tooltip>
);

const ModelBar = ({
  usage,
  selectedModel,
  onSelectModel,
}: {
  usage: AssistantUsage;
  selectedModel: string;
  onSelectModel: (model: string) => void;
}) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const left = usage.left ?? 100;
  const level = left <= 10 ? "error" : left <= 25 ? "warning" : "success";
  return (
    <Box
      sx={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        justifyContent: "center",
        gap: "0.4rem",
        paddingTop: "0.5rem",
      }}
    >
      {usage.fallback || selectedModel ? (
        <Select
          variant="standard"
          value={selectedModel}
          onChange={(event) => onSelectModel(event.target.value)}
          displayEmpty
          disableUnderline
          inputProps={{ "aria-label": "Assistant model" }}
          sx={{
            ...pillSx,
            color: selectedModel ? FALLBACK_COLOR : MAIN_COLOR,
            backgroundColor: alpha(
              selectedModel ? FALLBACK_COLOR : MAIN_COLOR,
              0.12,
            ),
            "& .MuiSelect-select": { paddingY: 0 },
            "& .MuiSelect-icon": { color: "inherit" },
          }}
        >
          <MenuItem dense value="">
            {usage.model}
          </MenuItem>
          {usage.fallback && (
            <MenuItem dense value={usage.fallback}>
              {usage.fallback}
            </MenuItem>
          )}
          {selectedModel && selectedModel !== usage.fallback && (
            <MenuItem dense value={selectedModel} disabled>
              {selectedModel} (unavailable)
            </MenuItem>
          )}
        </Select>
      ) : (
        <Box
          component="span"
          sx={{
            ...pillSx,
            color: MAIN_COLOR,
            backgroundColor: alpha(MAIN_COLOR, 0.12),
          }}
        >
          {usage.model}
        </Box>
      )}
      {usage.limit ? (
        <>
          <Box
            component="button"
            type="button"
            onClick={(event) => setAnchor(event.currentTarget)}
            sx={{
              ...pillSx,
              border: 0,
              cursor: "pointer",
              color: `${level}.main`,
              backgroundColor: (theme) =>
                alpha(theme.palette[level].main, 0.12),
            }}
          >
            {left}% of this month’s budget left
          </Box>
          <Popover
            open={Boolean(anchor)}
            anchorEl={anchor}
            onClose={() => setAnchor(null)}
            anchorOrigin={{ vertical: "top", horizontal: "center" }}
            transformOrigin={{ vertical: "bottom", horizontal: "center" }}
            slotProps={{ paper: { sx: { borderRadius: "10px" } } }}
          >
            <Box
              sx={{
                display: "flex",
                flexDirection: "column",
                gap: "0.4rem",
                padding: "0.6rem 0.8rem",
                fontSize: "0.75rem",
              }}
            >
              <span>{100 - left}% of this month’s budget used.</span>
              {usage.fallback && (
                <Box
                  component="span"
                  sx={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "0.3rem",
                  }}
                >
                  Next model in automatic mode
                  <Box
                    component="span"
                    sx={{
                      ...pillSx,
                      color: FALLBACK_COLOR,
                      backgroundColor: alpha(FALLBACK_COLOR, 0.12),
                    }}
                  >
                    {usage.fallback}
                  </Box>
                </Box>
              )}
            </Box>
          </Popover>
        </>
      ) : null}
    </Box>
  );
};

interface AssistantThreadProps {
  channel: string;
  target: CommentTarget | null;
}

const AssistantThread = ({ channel, target }: AssistantThreadProps) => {
  const theme = useTheme();
  const { pathname } = useLocation();
  const { data: messages = [] } = useGetAssistantConversationQuery(channel);
  const { data: usage } = useGetAssistantUsageQuery();
  const [askAssistant] = useAskAssistantMutation();
  const { activeObjId, getNotebookContext } = useNotebookBridge();
  const [question, setQuestion] = useState("");
  const [selectedModel, setSelectedModel] = useState("");
  const listRef = useRef<HTMLDivElement | null>(null);

  const answered = messages[messages.length - 1]?.system ?? true;

  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [channel, messages.length]);

  const ask = (prompt?: string) => {
    const text = (prompt ?? question).trim();
    if (!text) return;
    setQuestion("");
    const brokerId = /^\/brokers\/(\d+)\/?$/.exec(pathname)?.[1];
    const pageContext = brokerId
      ? { context_type: "broker_alerts", context_id: brokerId }
      : pathname === "/sources"
        ? { context_type: "sources", context_id: pathname }
        : {};
    const notebook =
      target?.type === "source" ? getNotebookContext(target.id) : null;
    askAssistant({
      text,
      channel,
      ...(selectedModel ? { model: selectedModel } : {}),
      ...(notebook ? { notebook_context: notebook } : {}),
      ...(target
        ? {
            context_type: target.type,
            context_id:
              target.type === "filter"
                ? `${target.brokerId}/${target.id}`
                : target.type === "gcn_event"
                  ? target.dateobs
                  : target.id,
          }
        : pageContext),
    })
      .unwrap()
      .catch(() => setQuestion(text));
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      ask();
    }
  };

  const targetLabel = !target
    ? null
    : target.type === "source"
      ? target.id
      : target.type === "filter"
        ? "this filter"
        : "this GCN event";

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        minHeight: 0,
      }}
    >
      <Box
        ref={listRef}
        sx={{
          display: "flex",
          flexDirection: "column",
          gap: "1.25rem",
          flexGrow: 1,
          minHeight: 0,
          overflowY: "auto",
          padding: "1rem 1rem 0.5rem",
        }}
      >
        {messages.length === 0 && (
          <Box
            sx={{
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: "0.5rem",
              flexGrow: 1,
              textAlign: "center",
            }}
          >
            <Box sx={{ fontSize: "1.15rem", fontWeight: 600 }}>
              How can I help?
            </Box>
            {targetLabel && (
              <Box sx={{ fontSize: "0.8rem", color: "text.secondary" }}>
                I can see you are on {targetLabel}
                {activeObjId === targetLabel && ", and its open notebook"}.
              </Box>
            )}
            <Box
              sx={{
                display: "flex",
                flexWrap: "wrap",
                justifyContent: "center",
                gap: "0.4rem",
                marginTop: "0.75rem",
              }}
            >
              {SUGGESTIONS[target?.type ?? "none"].map((suggestion) => (
                <Box
                  key={suggestion}
                  component="button"
                  type="button"
                  onClick={() => ask(suggestion)}
                  sx={{
                    padding: "0.35rem 0.8rem",
                    borderRadius: "999px",
                    border: 1,
                    borderColor: "divider",
                    backgroundColor: "transparent",
                    font: "inherit",
                    fontSize: "0.8rem",
                    color: "text.primary",
                    cursor: "pointer",
                    transition: "background-color 150ms",
                    "&:hover": {
                      backgroundColor: alpha(theme.palette.text.primary, 0.05),
                    },
                  }}
                >
                  {suggestion}
                </Box>
              ))}
            </Box>
          </Box>
        )}
        {messages.map((message) =>
          message.system ? (
            <Box key={message.id}>
              <Box sx={labelSx}>
                Assistant
                {message.model && (
                  <ModelDot model={message.model} main={usage?.model} />
                )}
              </Box>
              <AssistantToolTrace
                calls={message.tool_calls ?? []}
                provenance={message.provenance ?? null}
              />
              <Box sx={markdownSx}>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {message.text}
                </ReactMarkdown>
              </Box>
              {(message.tool_calls ?? [])
                .filter(
                  (call) =>
                    call.ok &&
                    call.name === "prepare_source_group_save" &&
                    typeof call.arguments["obj_id"] === "string" &&
                    typeof call.arguments["group_id"] === "number",
                )
                .slice(-1)
                .map(({ arguments: { obj_id: objId, group_id: groupId } }) => (
                  <AssistantSourceSave
                    key={`${objId}/${groupId}`}
                    objId={objId}
                    groupId={groupId}
                  />
                ))}
              {message.proposal && isFilterProposal(message.proposal) && (
                <AssistantFilterProposal proposal={message.proposal} />
              )}
              {(message.proposal?.analyses ?? []).map((run) => (
                <AssistantAnalysisProposal
                  key={run.analysis_service_id}
                  run={run}
                  offeredAt={message.created_at}
                />
              ))}
              {(message.proposal?.notebook_cells ?? []).map((cell, index) => (
                <AssistantNotebookProposal key={index} cell={cell} />
              ))}
            </Box>
          ) : (
            <Box
              key={message.id}
              sx={(t) => ({
                ...markdownSx(t),
                ...bubbleSx(t, true, "right"),
                alignSelf: "flex-end",
                maxWidth: "85%",
              })}
            >
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {message.text}
              </ReactMarkdown>
            </Box>
          ),
        )}
        {!answered && (
          <Box>
            <Box sx={labelSx}>Assistant</Box>
            <Box
              sx={{
                width: "fit-content",
                fontSize: "0.875rem",
                color: "transparent",
                backgroundImage: `linear-gradient(90deg, ${theme.palette.text.secondary} 35%, ${theme.palette.text.primary} 50%, ${theme.palette.text.secondary} 65%)`,
                backgroundSize: "300% 100%",
                backgroundClip: "text",
                animation: "assistant-shimmer 1.8s linear infinite",
                "@keyframes assistant-shimmer": {
                  from: { backgroundPosition: "100% 0" },
                  to: { backgroundPosition: "0 0" },
                },
              }}
            >
              Thinking…
            </Box>
          </Box>
        )}
      </Box>
      <Box sx={{ padding: "0.5rem 0.75rem 0.75rem" }}>
        <Box sx={(t) => composerSx(t)}>
          <InputBase
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask anything"
            name="question"
            fullWidth
            multiline
            maxRows={6}
            sx={{ fontSize: "0.875rem", paddingY: "0.3rem" }}
          />
          <IconButton
            aria-label="Send"
            size="small"
            disabled={!question.trim()}
            onClick={() => ask()}
            sx={sendButtonSx}
          >
            <ArrowUpwardIcon sx={{ fontSize: "1.1rem" }} />
          </IconButton>
        </Box>
        {usage?.model && (
          <ModelBar
            usage={usage}
            selectedModel={selectedModel}
            onSelectModel={setSelectedModel}
          />
        )}
      </Box>
    </Box>
  );
};

export default AssistantThread;
