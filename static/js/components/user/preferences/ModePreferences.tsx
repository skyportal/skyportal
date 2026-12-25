import SegmentedControl from "../../SegmentedControl";
import { UI_MODE_OPTIONS } from "../../source/sourcePresets";
import { useSourceViewPrefs } from "../../source/useSourceViewPrefs";

const ModePreferences = () => {
  const { uiMode, setUiMode } = useSourceViewPrefs();
  return (
    <SegmentedControl
      value={uiMode}
      options={UI_MODE_OPTIONS}
      onChange={setUiMode}
    />
  );
};

export default ModePreferences;
