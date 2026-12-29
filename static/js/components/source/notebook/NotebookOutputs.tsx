import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { alpha, type Theme } from "@mui/material/styles";

import NotebookActionCard from "./NotebookActionCard";
import type { CellOutput } from "./pyodideRunner";

const textSx = {
  m: 0,
  fontFamily: "monospace",
  fontSize: "0.8rem",
  lineHeight: 1.5,
  whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
} as const;

const errorSx = (theme: Theme) => ({
  ...textSx,
  p: 1,
  borderRadius: 1.5,
  color:
    theme.palette.mode === "dark"
      ? theme.palette.error.light
      : theme.palette.error.dark,
  backgroundColor: alpha(theme.palette.error.main, 0.08),
});

const tableSx = (theme: Theme) => ({
  borderCollapse: "collapse",
  fontSize: "0.8rem",
  fontVariantNumeric: "tabular-nums",
  "& th, & td": {
    px: 1,
    py: 0.4,
    textAlign: "left",
    borderBottom: `1px solid ${theme.palette.divider}`,
    whiteSpace: "nowrap",
  },
  "& th": { fontWeight: 600 },
});

interface NotebookOutputsProps {
  objId: string;
  outputs: CellOutput[];
}

const NotebookOutputs = ({ objId, outputs }: NotebookOutputsProps) => (
  <Box
    data-testid="notebook-outputs"
    sx={{ display: "flex", flexDirection: "column", gap: 1, minWidth: 0 }}
  >
    {outputs.map((output, index) => {
      switch (output.kind) {
        case "stream":
          return (
            <Box
              key={index}
              component="pre"
              sx={
                output.stream === "stderr"
                  ? { ...textSx, color: "text.secondary" }
                  : textSx
              }
            >
              {output.text}
            </Box>
          );
        case "text":
          return (
            <Box key={index} component="pre" sx={textSx}>
              {output.text}
            </Box>
          );
        case "error":
          return (
            <Box key={index} component="pre" sx={errorSx}>
              {output.traceback}
            </Box>
          );
        case "image":
          return (
            // Matplotlib draws on white, in dark mode too.
            <Box
              key={index}
              component="img"
              src={`data:image/png;base64,${output.data}`}
              alt="Plot from this cell"
              sx={{
                maxWidth: "100%",
                alignSelf: "flex-start",
                borderRadius: 1,
              }}
            />
          );
        case "table":
          return (
            <Box key={index} sx={{ overflow: "auto", maxHeight: "24rem" }}>
              <Box component="table" sx={tableSx}>
                <thead>
                  <tr>
                    {output.columns.map((column, i) => (
                      <th key={i}>{column}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {output.rows.map((row, i) => (
                    <tr key={i}>
                      {row.map((value, j) => (
                        <td key={j}>{value}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </Box>
              {output.truncated && (
                <Typography variant="caption" color="text.secondary">
                  First {output.rows.length} rows
                </Typography>
              )}
            </Box>
          );
        case "action":
          return (
            <NotebookActionCard
              key={output.actionId}
              objId={objId}
              action={output}
            />
          );
        default:
          return null;
      }
    })}
  </Box>
);

export default NotebookOutputs;
