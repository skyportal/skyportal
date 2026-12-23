import { useState } from "react";

import Divider from "@mui/material/Divider";
import ListSubheader from "@mui/material/ListSubheader";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { showNotification } from "baselayer/components/Notifications";

import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import {
  SCIENCE_PRESET_OPTIONS,
  UI_MODE_OPTIONS,
  type ResolvedSourceView,
  type SciencePresetId,
  type UiMode,
} from "./sourcePresets";

interface SourceViewMenuProps {
  view: ResolvedSourceView;
  onSelectPreset: (preset: SciencePresetId) => void;
  onSelectUiMode: (mode: UiMode) => void;
}

const SourceViewMenu = ({
  view,
  onSelectPreset,
  onSelectUiMode,
}: SourceViewMenuProps) => {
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
    <>
      <Button
        secondary
        size="small"
        endIcon={<ExpandMoreIcon />}
        aria-haspopup="true"
        aria-expanded={Boolean(anchorEl)}
        onClick={(e: any) => setAnchorEl(e.currentTarget)}
      >
        View: {view.preset.label}
      </Button>
      <Menu
        transitionDuration={50}
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={close}
        slotProps={{ list: { dense: true } }}
      >
        {SCIENCE_PRESET_OPTIONS.map(({ value, label }) => (
          <MenuItem
            key={value}
            selected={value === view.presetId}
            onClick={() => {
              onSelectPreset(value);
              close();
            }}
          >
            {label}
          </MenuItem>
        ))}
        <Divider />
        <ListSubheader sx={{ lineHeight: "2rem" }}>Mode</ListSubheader>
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
    </>
  );
};

export default SourceViewMenu;
