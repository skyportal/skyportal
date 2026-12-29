import { useState } from "react";
import { useNavigate } from "react-router-dom";

import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";

import { useNotebookBridge } from "../../contexts/NotebookBridgeContext";
import type { AssistantNotebookCell } from "../../ducks/assistant";
import { useGetConfigQuery } from "../../ducks/config";
import { cardNoteSx, cardSx, cardTitleSx, pillButtonSx } from "./chatStyles";

// A cell the assistant wrote; it reaches the notebook only from these buttons.
const AssistantNotebookProposal = ({
  cell,
}: {
  cell: AssistantNotebookCell;
}) => {
  const navigate = useNavigate();
  const { activeObjId, proposeInsert } = useNotebookBridge();
  const enabled = useGetConfigQuery().data?.["notebookEnabled"] === true;
  const [added, setAdded] = useState(false);
  const open = activeObjId === cell.obj_id;

  const insert = (run: boolean) => {
    proposeInsert({ obj_id: cell.obj_id, code: cell.code, run });
    setAdded(true);
    if (!open) navigate(`/source/${cell.obj_id}/notebook`);
  };

  return (
    <Box sx={cardSx} data-testid="assistant-notebook-cell">
      <Box>
        <Typography sx={cardTitleSx}>
          {cell.title || "Notebook cell"} for {cell.obj_id}
        </Typography>
        {cell.description && (
          <Typography sx={cardNoteSx}>{cell.description}</Typography>
        )}
      </Box>
      <Box
        component="pre"
        sx={(theme) => ({
          alignSelf: "stretch",
          m: 0,
          p: "0.6rem 0.75rem",
          maxHeight: "16rem",
          overflow: "auto",
          borderRadius: "8px",
          fontSize: "0.75rem",
          backgroundColor: alpha(theme.palette.text.primary, 0.05),
        })}
      >
        {cell.code}
      </Box>
      {enabled && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: "0.4rem" }}>
          {open && (
            <Button
              size="small"
              variant="contained"
              disableElevation
              onClick={() => insert(true)}
              sx={pillButtonSx}
            >
              Insert and run
            </Button>
          )}
          <Button
            size="small"
            variant={open ? "outlined" : "contained"}
            disableElevation
            onClick={() => insert(false)}
            sx={pillButtonSx}
          >
            {open ? "Insert" : "Open in notebook"}
          </Button>
        </Box>
      )}
      {added && open && (
        <Typography sx={cardNoteSx}>Added to the notebook.</Typography>
      )}
    </Box>
  );
};

export default AssistantNotebookProposal;
