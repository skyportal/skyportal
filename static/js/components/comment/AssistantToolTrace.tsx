import { useState } from "react";

import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Box from "@mui/material/Box";
import Collapse from "@mui/material/Collapse";
import Tooltip from "@mui/material/Tooltip";

import { ArtifactProvenance, AssistantToolCall } from "../../ducks/assistant";
import AssistantPipeline from "./AssistantPipeline";
import { chevronSx, linkButtonSx } from "./chatStyles";

// The arguments worth showing in the one-line summary of a call.
const KEY_ARGS = [
  "survey",
  "search",
  "prefix",
  "name",
  "filter_id",
  "fid",
  "dateobs",
  "credible_level",
  "start_jd",
  "end_jd",
];

const describe = (call: AssistantToolCall) => {
  const shown = KEY_ARGS.filter((k) => call.arguments?.[k] != null).map(
    (k) => `${k}: ${call.arguments[k]}`,
  );
  return shown.join(", ");
};

interface AssistantToolTraceProps {
  calls: AssistantToolCall[];
  provenance?: ArtifactProvenance | null;
}

const AssistantToolTrace = ({
  calls,
  provenance = null,
}: AssistantToolTraceProps) => {
  const [open, setOpen] = useState(false);
  const isStale = provenance?.status === "stale";
  if (!calls?.length && !isStale) return null;

  const failed = calls.filter((call) => !call.ok).length;

  return (
    <Box sx={{ marginBottom: "0.5rem" }}>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "0.4rem",
        }}
      >
        {calls.length > 0 && (
          <Box
            component="button"
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
            sx={linkButtonSx}
          >
            <span>
              {calls.length} {calls.length === 1 ? "step" : "steps"}
              {failed > 0 && (
                <Box component="span" sx={{ color: "error.main" }}>
                  , {failed} failed
                </Box>
              )}
            </span>
            <ExpandMoreIcon sx={chevronSx(open)} />
          </Box>
        )}
        {isStale && (
          <Tooltip title={provenance?.stale_reason}>
            <Box
              component="span"
              sx={{ fontSize: "0.75rem", color: "warning.main" }}
            >
              GCN event updated since
            </Box>
          </Tooltip>
        )}
      </Box>
      <Collapse in={open} unmountOnExit>
        <Box
          component="ol"
          sx={{
            display: "flex",
            flexDirection: "column",
            gap: "0.5rem",
            listStyle: "none",
            margin: "0.4rem 0 0.25rem 0.25rem",
            padding: "0 0 0 0.85rem",
            borderLeft: 2,
            borderColor: "divider",
          }}
        >
          {calls.map((call, index) => (
            <Box
              component="li"
              key={`${call.name}-${index}`}
              sx={{ position: "relative", fontSize: "0.75rem", minWidth: 0 }}
            >
              <Box
                title={call.ok ? "Succeeded" : "Failed"}
                sx={(theme) => ({
                  position: "absolute",
                  left: "calc(-0.85rem - 5px)",
                  top: "0.4rem",
                  width: 8,
                  height: 8,
                  borderRadius: "50%",
                  backgroundColor: call.ok
                    ? theme.palette.success.main
                    : theme.palette.error.main,
                  boxShadow: `0 0 0 2px ${theme.palette.background.paper}`,
                })}
              />
              <Box component="code" sx={{ fontWeight: 600 }}>
                {call.name}
              </Box>
              {describe(call) && (
                <Box component="span" sx={{ color: "text.secondary" }}>
                  {" "}
                  {describe(call)}
                </Box>
              )}
              <Box sx={{ color: "text.secondary", overflowWrap: "anywhere" }}>
                {call.summary}
              </Box>
              <AssistantPipeline
                label="Filter"
                pipeline={
                  call.arguments?.["pipeline"] ?? call.arguments?.["conditions"]
                }
              />
            </Box>
          ))}
        </Box>
      </Collapse>
    </Box>
  );
};

export default AssistantToolTrace;
