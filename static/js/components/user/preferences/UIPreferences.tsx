import Box from "@mui/material/Box";
import CardActionArea from "@mui/material/CardActionArea";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";

import {
  OptionTile,
  PreferenceOptions,
} from "../../notifications/PreferenceOption";
import SegmentedControl from "../../SegmentedControl";
import {
  SCIENCE_PRESET_ORDER,
  SCIENCE_PRESETS,
  UI_MODE_OPTIONS,
} from "../../source/sourcePresets";
import { useSourceViewPrefs } from "../../source/useSourceViewPrefs";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../../ducks/profile";

const TOGGLES = [
  { key: "invertThumbnails", label: "Invert thumbnails" },
  { key: "useAMPM", label: "AM/PM times", text: "Instead of 24-hour times." },
  { key: "useRefMag", label: "Use reference magnitude" },
  { key: "showBotComments", label: "Show bot comments" },
  { key: "hideMLClassifications", label: "Hide ML classifications" },
  { key: "showSimilarSources", label: "Show similar sources" },
  {
    key: "hideSourceSummary",
    label: "Hide source summaries",
    text: "On source pages.",
  },
  {
    key: "showAISourceSummary",
    label: "Show AI source summaries",
    text: "On source pages.",
    hidden: (prefs: any) => prefs?.hideSourceSummary === true,
  },
  {
    key: "hideDataFromDiscovery",
    label: "Hide my data",
    text: "Never tell others it exists, or let them ask for it.",
  },
];

const UIPreferences = () => {
  const { data: profile } = useGetProfileQuery();
  const preferences = profile?.preferences as any;
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const {
    sciencePreset,
    uiMode,
    autoAdaptSourcePreset,
    setSciencePreset,
    setUiMode,
    setAutoAdaptSourcePreset,
  } = useSourceViewPrefs();

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2.5 }}>
      <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1.5,
          }}
        >
          <Box>
            <Typography variant="subtitle2">Experience mode</Typography>
            <Typography variant="caption" color="text.secondary">
              Guided simplifies controls for newcomers, Standard balances
              everyday science without operational clutter, and Expert shows
              everything at full density.
            </Typography>
          </Box>
          <SegmentedControl
            value={uiMode}
            options={UI_MODE_OPTIONS}
            onChange={setUiMode}
          />
        </Box>

        <Box>
          <Typography variant="subtitle2" sx={{ mb: 0.75 }}>
            Default science-case view
          </Typography>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: {
                xs: "1fr",
                sm: "repeat(2, 1fr)",
              },
              gap: 1,
            }}
          >
            {SCIENCE_PRESET_ORDER.map((id) => {
              const preset = SCIENCE_PRESETS[id];
              const selected = sciencePreset === id;
              return (
                <CardActionArea
                  key={id}
                  onClick={() => setSciencePreset(id)}
                  data-testid={`pref-science-preset-${id}`}
                  sx={(theme) => ({
                    p: 1.5,
                    borderRadius: 2,
                    border: 1,
                    borderColor: selected ? "primary.main" : "divider",
                    bgcolor: selected
                      ? alpha(theme.palette.primary.main, 0.08)
                      : "background.paper",
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "flex-start",
                    gap: 0.25,
                  })}
                >
                  <Typography
                    variant="body2"
                    sx={{ fontWeight: selected ? 700 : 600 }}
                  >
                    {preset.label}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {preset.description}
                  </Typography>
                </CardActionArea>
              );
            })}
          </Box>
        </Box>

        <PreferenceOptions>
          <OptionTile
            checked={autoAdaptSourcePreset}
            name="autoAdaptSourcePreset"
            title="Auto-switch to Solar System view for moving objects"
            text="Applies automatically when inspecting an object flagged as a Solar System body."
            onToggle={setAutoAdaptSourcePreset}
          />
        </PreferenceOptions>
      </Box>

      <PreferenceOptions>
        {TOGGLES.filter(({ hidden }) => !hidden?.(preferences)).map(
          ({ key, label, text }) => (
            <OptionTile
              key={key}
              checked={preferences?.[key] === true}
              name={key}
              title={label}
              text={text}
              onToggle={(checked) => updateUserPreferences({ [key]: checked })}
            />
          ),
        )}
      </PreferenceOptions>
    </Box>
  );
};

export default UIPreferences;
