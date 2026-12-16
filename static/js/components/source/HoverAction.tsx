import { ReactNode } from "react";
import Box from "@mui/material/Box";

const HoverAction = ({ children }: { children: ReactNode }) => (
  <Box
    component="span"
    sx={{
      position: "absolute",
      left: "100%",
      top: "50%",
      transform: "translateY(-50%)",
      ml: "-1px",
      display: "flex",
      opacity: 0,
      transition: "opacity 0.15s",
      "*:hover > &, *:focus-within > &": { opacity: 1 },
      "@media (hover: none)": { opacity: 1 },
      "& .MuiIconButton-root": {
        p: "1px",
        color: "text.secondary",
        "&:hover": { color: "primary.main" },
      },
      "& .MuiSvgIcon-root": { fontSize: "0.75rem" },
    }}
  >
    {children}
  </Box>
);

export default HoverAction;
