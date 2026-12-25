import { useState } from "react";

import Box from "@mui/material/Box";
import Divider from "@mui/material/Divider";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { showNotification } from "baselayer/components/Notifications";

import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import softButtonsSx from "../softButtons";
import {
  SCIENCE_PRESET_OPTIONS,
  UI_MODE_OPTIONS,
  type ResolvedSourceView,
  type SciencePresetId,
  type UiMode,
} from "./sourcePresets";

interface SourceViewBarProps {
  view: ResolvedSourceView;
  onSelectPreset: (preset: SciencePresetId) => void;
  onSelectUiMode: (mode: UiMode) => void;
}

const SourceViewBar = ({
  view,
  onSelectPreset,
  onSelectUiMode,
}: SourceViewBarProps) => {
  const dispatch = useAppDispatch();
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const close = () => setAnchorEl(null);

  const copyLink = () => {
    const url = new URL(window.location.href);
    url.searchParams.set("preset", view.presetId);
    navigator.clipboard.writeText(url.toString());
    dispatch(showNotification("Link copied to clipboard"));
    close();
  };

  return (
    <Box
      sx={(theme) => ({
        ...softButtonsSx(theme),
        display: "flex",
        alignItems: "center",
        gap: 1,
        borderBottom: 1,
        borderColor: "divider",
      })}
    >
      <Tabs
        value={view.presetId}
        onChange={(_, value) => onSelectPreset(value)}
        variant="scrollable"
        scrollButtons={false}
        aria-label="Source page view"
        sx={{ flex: 1, minWidth: 0 }}
      >
        {SCIENCE_PRESET_OPTIONS.map(({ value, label }) => (
          <Tab key={value} value={value} label={label} />
        ))}
      </Tabs>
      <Button
        secondary
        size="small"
        endIcon={<ExpandMoreIcon />}
        aria-haspopup="true"
        aria-expanded={Boolean(anchorEl)}
        onClick={(e: any) => setAnchorEl(e.currentTarget)}
      >
        {UI_MODE_OPTIONS.find(({ value }) => value === view.uiMode)?.label}
      </Button>
      <Menu
        transitionDuration={50}
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={close}
        slotProps={{ list: { dense: true } }}
      >
        {UI_MODE_OPTIONS.map(({ value, label }) => (
          <MenuItem
            key={value}
            selected={value === view.uiMode}
            onClick={() => {
              onSelectUiMode(value);
              close();
            }}
          >
            {label}
          </MenuItem>
        ))}
        <Divider />
        <MenuItem onClick={copyLink}>Copy link to this view</MenuItem>
      </Menu>
    </Box>
  );
};

export default SourceViewBar;
