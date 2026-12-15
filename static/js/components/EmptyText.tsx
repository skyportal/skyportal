import type { ReactNode } from "react";
import Box from "@mui/material/Box";
import type { SxProps, Theme } from "@mui/material/styles";

interface EmptyTextProps {
  children: ReactNode;
  sx?: SxProps<Theme>;
  id?: string;
  section?: boolean;
}

const EmptyText = ({ children, sx = {}, id, section }: EmptyTextProps) => (
  <Box
    id={id}
    data-section-empty={section || undefined}
    sx={[
      {
        padding: "0.25rem 0.5rem",
        textAlign: "center",
        fontSize: "0.8rem",
        color: "text.secondary",
      },
      ...(Array.isArray(sx) ? sx : [sx]),
    ]}
  >
    {children}
  </Box>
);

export default EmptyText;
