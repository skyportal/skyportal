import { useState } from "react";

import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Box from "@mui/material/Box";
import Collapse from "@mui/material/Collapse";
import { alpha } from "@mui/material/styles";

import { chevronSx, linkButtonSx } from "./chatStyles";

interface AssistantPipelineProps {
  label: string;
  pipeline: unknown;
}

const AssistantPipeline = ({ label, pipeline }: AssistantPipelineProps) => {
  const [open, setOpen] = useState(false);
  if (!pipeline) return null;

  return (
    <>
      <Box
        component="button"
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        sx={linkButtonSx}
      >
        {label}
        <ExpandMoreIcon sx={chevronSx(open)} />
      </Box>
      <Collapse in={open} unmountOnExit sx={{ alignSelf: "stretch" }}>
        <Box
          component="pre"
          sx={(theme) => ({
            margin: 0,
            padding: "0.5rem 0.65rem",
            maxHeight: "12rem",
            overflow: "auto",
            fontSize: "0.7rem",
            borderRadius: "8px",
            backgroundColor: alpha(theme.palette.text.primary, 0.05),
          })}
        >
          {JSON.stringify(pipeline, null, 2)}
        </Box>
      </Collapse>
    </>
  );
};

export default AssistantPipeline;
