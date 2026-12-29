import type { ReactNode } from "react";

import AddIcon from "@mui/icons-material/Add";
import RemoveIcon from "@mui/icons-material/Remove";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import Typography from "@mui/material/Typography";

export const ControlsPanel = ({ children }: { children: ReactNode }) => (
  <Box
    sx={{
      display: "flex",
      flexDirection: "column",
      gap: 1.5,
      mx: 2,
      mt: 1,
      px: 2,
      py: 1.5,
      borderRadius: 2,
      bgcolor: "action.hover",
      "& .MuiFormControlLabel-root": { ml: -0.5, mr: 0 },
      "& .MuiFormControlLabel-label": { fontSize: "0.875rem" },
      "& .MuiOutlinedInput-root": { fontSize: "0.875rem" },
      "& .MuiOutlinedInput-input": { py: 0.75 },
    }}
  >
    {children}
  </Box>
);

export const MarkerSizeControl = ({
  markerSize,
  onMarkerSizeChange,
  rowClassName,
  labelClassName,
}: {
  markerSize: any;
  onMarkerSizeChange: (size: any) => void;
  rowClassName: string;
  labelClassName: string;
}) => (
  <Box className={rowClassName}>
    <Typography className={labelClassName}>Marker size</Typography>
    <Box
      sx={{
        display: "flex",
        alignItems: "center",
        border: 1,
        borderColor: "divider",
        borderRadius: 1,
        bgcolor: "background.paper",
      }}
    >
      <IconButton
        size="small"
        aria-label="Smaller markers"
        onClick={() =>
          onMarkerSizeChange(markerSize - 1 < 1 ? 1 : markerSize - 1)
        }
      >
        <RemoveIcon fontSize="small" />
      </IconButton>
      <InputBase
        value={markerSize}
        onChange={(e) => {
          const newValue = parseInt(e.target.value, 10);
          if (!Number.isNaN(newValue)) {
            onMarkerSizeChange(Math.max(Math.min(20, newValue), 1));
          } else {
            onMarkerSizeChange(e.target.value);
          }
        }}
        sx={{
          width: "2rem",
          fontSize: "0.875rem",
          "& input": { textAlign: "center", p: 0 },
        }}
      />
      <IconButton
        size="small"
        aria-label="Larger markers"
        onClick={() =>
          onMarkerSizeChange(markerSize + 1 > 20 ? 20 : markerSize + 1)
        }
      >
        <AddIcon fontSize="small" />
      </IconButton>
    </Box>
  </Box>
);
