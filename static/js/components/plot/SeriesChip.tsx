import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";

interface SeriesChipProps {
  label: string;
  // A swatch is a dot unless a CSS clip path gives it another shape.
  swatches: { color: string; clipPath?: string }[];
  shown: boolean;
  tooltip: string;
  onToggle: () => void;
  onIsolate: () => void;
}

// Works like a Plotly legend entry, for switching series outside the plot.
const SeriesChip = ({
  label,
  swatches,
  shown,
  tooltip,
  onToggle,
  onIsolate,
}: SeriesChipProps) => (
  <Tooltip title={tooltip} enterDelay={600}>
    <Chip
      size="small"
      variant="outlined"
      clickable
      aria-label={label}
      aria-pressed={shown}
      label={
        <>
          {swatches.map(({ color, clipPath }) => (
            <Box
              key={color}
              component="span"
              sx={{
                flexShrink: 0,
                width: 10,
                height: 10,
                ...(clipPath ? { clipPath } : { borderRadius: "50%" }),
                bgcolor: color,
                opacity: shown ? 1 : 0.3,
              }}
            />
          ))}
          <Box
            component="span"
            sx={{ ml: 0.25, overflow: "hidden", textOverflow: "ellipsis" }}
          >
            {label}
          </Box>
        </>
      }
      onClick={(e) => {
        if (e.detail === 2) onIsolate();
        else if (e.detail < 2) onToggle();
      }}
      sx={{
        height: 28,
        fontWeight: 600,
        fontSize: "0.875rem",
        bgcolor: shown ? "background.paper" : "transparent",
        color: shown ? "text.primary" : "text.disabled",
        borderColor: "divider",
        borderStyle: shown ? "solid" : "dashed",
        boxShadow: shown ? "0 1px 2px rgba(0, 0, 0, 0.08)" : "none",
        transition: "all 0.15s",
        "&:hover": { borderColor: "primary.main" },
        "& .MuiChip-label": {
          display: "flex",
          alignItems: "center",
          gap: 0.5,
          px: 1.25,
        },
      }}
    />
  </Tooltip>
);

export default SeriesChip;
