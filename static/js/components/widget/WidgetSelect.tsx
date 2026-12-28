import { useState } from "react";

import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";

import Button from "../Button";
import { muted } from "./WidgetCard";

interface WidgetSelectProps<T extends string> {
  value: T;
  label?: string;
  options: readonly { value: T; label: string; testId?: string }[];
  onChange: (value: T) => void;
  testId?: string;
}

const WidgetSelect = <T extends string>({
  value,
  label,
  options,
  onChange,
  testId,
}: WidgetSelectProps<T>) => {
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);

  return (
    <>
      <Button
        size="small"
        onClick={(e: any) => setAnchorEl(e.currentTarget)}
        endIcon={<ExpandMoreIcon />}
        data-testid={testId}
        sx={{
          textTransform: "none",
          fontWeight: 500,
          color: "text.secondary",
          bgcolor: muted(0.06),
          borderRadius: 2,
          minWidth: 0,
          py: 0.125,
          px: 1,
          "& .MuiButton-endIcon": { ml: 0.25 },
        }}
      >
        {options.find((option) => option.value === value)?.label ?? label}
      </Button>
      <Menu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={() => setAnchorEl(null)}
        transitionDuration={50}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
      >
        {options.map((option) => (
          <MenuItem
            key={option.value}
            dense
            selected={option.value === value}
            data-testid={option.testId}
            onClick={() => {
              onChange(option.value);
              setAnchorEl(null);
            }}
          >
            {option.label}
          </MenuItem>
        ))}
      </Menu>
    </>
  );
};

export default WidgetSelect;
