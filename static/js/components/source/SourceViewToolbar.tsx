import { useState } from "react";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import ListItemText from "@mui/material/ListItemText";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import CheckIcon from "@mui/icons-material/Check";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import LinkIcon from "@mui/icons-material/Link";
import TuneIcon from "@mui/icons-material/Tune";

import SegmentedControl from "../SegmentedControl";
import {
  SCIENCE_PRESET_ORDER,
  SCIENCE_PRESETS,
  UI_MODE_OPTIONS,
  type ResolvedSourceView,
  type SciencePresetId,
  type UiMode,
} from "./sourcePresets";

interface SourceViewToolbarProps {
  view: ResolvedSourceView;
  onSelectPreset: (preset: SciencePresetId) => void;
  onSelectUiMode: (mode: UiMode) => void;
  onClearUrlOverride?: () => void;
}

const SourceViewToolbar = ({
  view,
  onSelectPreset,
  onSelectUiMode,
  onClearUrlOverride,
}: SourceViewToolbarProps) => {
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const [copied, setCopied] = useState(false);

  const handleCopyLink = () => {
    const url = new URL(window.location.href);
    url.searchParams.set("preset", view.presetId);
    navigator.clipboard?.writeText(url.toString()).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <Box
      data-testid="source-view-toolbar"
      sx={(theme) => ({
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        justifyContent: "space-between",
        gap: 1,
        px: 1,
        py: 0.5,
        mb: 0.75,
        borderRadius: 1.5,
        bgcolor: alpha(theme.palette.text.primary, 0.03),
        border: 1,
        borderColor: "divider",
      })}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 0.75,
          flexWrap: "wrap",
        }}
      >
        <Tooltip title={view.preset.description}>
          <Chip
            size="small"
            icon={<TuneIcon sx={{ fontSize: "0.95rem !important" }} />}
            deleteIcon={<ExpandMoreIcon />}
            onDelete={(e) =>
              setAnchorEl(
                (e.currentTarget.closest("[role=button]") as HTMLElement) ||
                  e.currentTarget,
              )
            }
            onClick={(e) => setAnchorEl(e.currentTarget)}
            label={`View: ${view.preset.label}`}
            variant="outlined"
            data-testid="source-preset-button"
            sx={{
              fontWeight: 600,
              bgcolor: "background.paper",
              "& .MuiChip-deleteIcon": { ml: 0 },
            }}
          />
        </Tooltip>

        {view.autoAdapted && (
          <Tooltip title="Automatically switched to Solar System view for a moving object">
            <Chip
              size="small"
              icon={<AutoAwesomeIcon sx={{ fontSize: "0.85rem !important" }} />}
              label="Auto"
              color="info"
              variant="outlined"
              sx={{ height: 22, fontSize: "0.7rem" }}
            />
          </Tooltip>
        )}

        {view.isUrlOverride && (
          <Tooltip title="Temporarily viewing the preset from this link. Click × to return to your default.">
            <Chip
              size="small"
              label="Link view"
              color="secondary"
              variant="outlined"
              onDelete={onClearUrlOverride}
              sx={{ height: 22, fontSize: "0.7rem" }}
            />
          </Tooltip>
        )}

        <Tooltip
          title={
            copied
              ? "View link copied!"
              : `Copy link to this source in ${view.preset.label} view`
          }
        >
          <IconButton
            size="small"
            onClick={handleCopyLink}
            aria-label="Copy link with current view preset"
            sx={{ p: 0.35 }}
          >
            {copied ? (
              <CheckIcon sx={{ fontSize: "0.95rem" }} color="success" />
            ) : (
              <LinkIcon sx={{ fontSize: "0.95rem" }} />
            )}
          </IconButton>
        </Tooltip>
      </Box>

      <Box sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
        <SegmentedControl
          size="small"
          value={view.uiMode}
          options={UI_MODE_OPTIONS}
          onChange={onSelectUiMode}
        />
      </Box>

      <Menu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={() => setAnchorEl(null)}
        slotProps={{ paper: { sx: { maxWidth: 320 } } }}
      >
        {SCIENCE_PRESET_ORDER.map((id) => {
          const preset = SCIENCE_PRESETS[id];
          const selected = id === view.presetId;
          return (
            <MenuItem
              key={id}
              selected={selected}
              data-testid={`source-preset-option-${id}`}
              onClick={() => {
                onSelectPreset(id);
                setAnchorEl(null);
              }}
              sx={{ alignItems: "flex-start", py: 1 }}
            >
              <ListItemText
                primary={
                  <Typography
                    variant="body2"
                    sx={{ fontWeight: selected ? 700 : 500 }}
                  >
                    {preset.label}
                  </Typography>
                }
                secondary={
                  <Typography
                    variant="caption"
                    color="text.secondary"
                    sx={{ whiteSpace: "normal", display: "block", mt: 0.25 }}
                  >
                    {preset.description}
                  </Typography>
                }
              />
            </MenuItem>
          );
        })}
      </Menu>
    </Box>
  );
};

export default SourceViewToolbar;
