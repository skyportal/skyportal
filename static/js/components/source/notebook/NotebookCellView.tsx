import { KeyboardEvent, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import DeleteOutlineIcon from "@mui/icons-material/DeleteOutlined";
import EditIcon from "@mui/icons-material/Edit";
import PlayArrowIcon from "@mui/icons-material/PlayArrow";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";

import Button from "../../Button";
import { markdownSx } from "../../comment/chatStyles";
import NotebookOutputs from "./NotebookOutputs";
import type { PageCell } from "./notebookCells";

const INDENT = "    ";

interface NotebookCellViewProps {
  objId: string;
  cell: PageCell;
  // Shown in place of the code of a setup cell.
  summary?: string | undefined;
  // The saved data is one line of up to megabytes, so its code never opens.
  locked?: boolean;
  onChange: (source: string) => void;
  onRun: () => void;
  onDelete: () => void;
}

const NotebookCellView = ({
  objId,
  cell,
  summary,
  locked = false,
  onChange,
  onRun,
  onDelete,
}: NotebookCellViewProps) => {
  const isCode = cell.cell_type === "code";
  const [editing, setEditing] = useState(!isCode && !cell.source);
  const [showCode, setShowCode] = useState(summary === undefined);

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === "Enter" &&
      (event.shiftKey || event.ctrlKey || event.metaKey)
    ) {
      event.preventDefault();
      if (isCode) onRun();
      else setEditing(false);
    } else if (event.key === "Escape") {
      // Tab indents, so this is the keyboard's way out of the cell.
      event.currentTarget.blur();
    } else if (isCode && event.key === "Tab" && !event.shiftKey) {
      event.preventDefault();
      const area = event.currentTarget;
      const { selectionStart: start, selectionEnd: end, value } = area;
      onChange(value.slice(0, start) + INDENT + value.slice(end));
      requestAnimationFrame(() =>
        area.setSelectionRange(start + INDENT.length, start + INDENT.length),
      );
    }
  };

  const editor = (
    <InputBase
      multiline
      fullWidth
      autoFocus={editing}
      value={cell.source}
      onChange={(event) => onChange(event.target.value)}
      onKeyDown={onKeyDown as any}
      onBlur={() => cell.source.trim() && setEditing(false)}
      placeholder={isCode ? "Python" : "Text, in Markdown"}
      inputProps={{
        "aria-label": isCode ? "Cell code" : "Cell text",
        spellCheck: !isCode,
      }}
      sx={(theme) => ({
        px: 1.25,
        py: 1,
        borderRadius: 1.5,
        backgroundColor: alpha(theme.palette.text.primary, 0.04),
        fontSize: "0.8rem",
        lineHeight: 1.5,
        ...(isCode && { fontFamily: "monospace" }),
      })}
    />
  );

  const deleteButton = (
    <Tooltip title="Delete cell">
      <IconButton size="small" aria-label="Delete cell" onClick={onDelete}>
        <DeleteOutlineIcon fontSize="small" />
      </IconButton>
    </Tooltip>
  );

  if (!isCode) {
    return (
      <Box
        data-testid={`notebook-cell-${cell.id}`}
        sx={{ display: "flex", gap: 1, alignItems: "flex-start" }}
      >
        <Box sx={{ width: "2.25rem", flexShrink: 0 }} />
        <Box sx={{ flexGrow: 1, minWidth: 0 }}>
          {editing ? (
            editor
          ) : (
            <Box sx={markdownSx} onDoubleClick={() => setEditing(true)}>
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {cell.source}
              </ReactMarkdown>
            </Box>
          )}
        </Box>
        {!editing && (
          <Tooltip title="Edit text">
            <IconButton
              size="small"
              aria-label="Edit text"
              onClick={() => setEditing(true)}
            >
              <EditIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
        {deleteButton}
      </Box>
    );
  }

  const busy = cell.state !== "idle";
  return (
    <Box
      data-testid={`notebook-cell-${cell.id}`}
      sx={{ display: "flex", gap: 1, alignItems: "flex-start" }}
    >
      <Box
        sx={{
          width: "2.25rem",
          flexShrink: 0,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
        }}
      >
        {busy ? (
          <Tooltip title={cell.state === "running" ? "Running" : "Waiting"}>
            <CircularProgress
              size={18}
              sx={{ my: 0.75 }}
              {...(cell.state === "queued" && {
                variant: "determinate" as const,
                value: 25,
              })}
            />
          </Tooltip>
        ) : (
          <Tooltip title="Run cell (Shift+Enter)">
            <IconButton size="small" aria-label="Run cell" onClick={onRun}>
              <PlayArrowIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ fontVariantNumeric: "tabular-nums" }}
        >
          {cell.count !== null && `[${cell.count}]`}
        </Typography>
      </Box>
      <Box
        sx={{
          flexGrow: 1,
          minWidth: 0,
          display: "flex",
          flexDirection: "column",
          gap: 1,
        }}
      >
        {summary !== undefined && (
          <Box
            sx={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 1,
              minHeight: "2rem",
            }}
          >
            <Typography variant="body2" color="text.secondary">
              {summary}
            </Typography>
            {!locked && (
              <Button size="small" onClick={() => setShowCode(!showCode)}>
                {showCode ? "Hide code" : "Show code"}
              </Button>
            )}
          </Box>
        )}
        {showCode && editor}
        {cell.outputs.length > 0 && (
          <NotebookOutputs objId={objId} outputs={cell.outputs} />
        )}
      </Box>
      {summary === undefined && deleteButton}
    </Box>
  );
};

export default NotebookCellView;
