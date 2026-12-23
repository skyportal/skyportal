import Stack from "@mui/material/Stack";

import { OptionTile } from "../../notifications/PreferenceOption";
import SegmentedControl from "../../SegmentedControl";
import { SCIENCE_PRESET_OPTIONS } from "../../source/sourcePresets";
import { useSourceViewPrefs } from "../../source/useSourceViewPrefs";

const SourceViewPreferences = () => {
  const {
    sciencePreset,
    autoAdaptSourcePreset,
    setSciencePreset,
    setAutoAdaptSourcePreset,
  } = useSourceViewPrefs();

  return (
    <Stack spacing={1.5} sx={{ alignItems: "flex-start" }}>
      <SegmentedControl
        value={sciencePreset}
        options={SCIENCE_PRESET_OPTIONS}
        onChange={setSciencePreset}
      />
      <OptionTile
        checked={autoAdaptSourcePreset}
        name="autoAdaptSourcePreset"
        title="Solar System view for moving objects"
        onToggle={setAutoAdaptSourcePreset}
      />
    </Stack>
  );
};

export default SourceViewPreferences;
