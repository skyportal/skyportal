import { useCallback, useState } from "react";

import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import {
  DEFAULT_SCIENCE_PRESET,
  DEFAULT_UI_MODE,
  isValidSciencePreset,
  isValidUiMode,
  type SciencePresetId,
  type UiMode,
} from "./sourcePresets";

/**
 * Per-user persona preset and Guided/Expert complexity preference.
 * Persists optimistically to `user.preferences` for signed-in users, and falls
 * back to local component state for anonymous / read-only viewers.
 */
export function useSourceViewPrefs() {
  const { data: profile } = useGetProfileQuery();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();

  const [localPreset, setLocalPreset] = useState<SciencePresetId | null>(null);
  const [localMode, setLocalMode] = useState<UiMode | null>(null);
  const [localAutoAdapt, setLocalAutoAdapt] = useState<boolean | null>(null);

  const canPersist = Boolean(profile?.id) && !profile?.is_anonymous;
  const prefs = profile?.preferences ?? {};

  const sciencePreset: SciencePresetId =
    (!canPersist && localPreset) ||
    (isValidSciencePreset(prefs["sciencePreset"])
      ? prefs["sciencePreset"]
      : DEFAULT_SCIENCE_PRESET);

  const uiMode: UiMode =
    (!canPersist && localMode) ||
    (isValidUiMode(prefs["uiMode"]) ? prefs["uiMode"] : DEFAULT_UI_MODE);

  const autoAdaptSourcePreset: boolean =
    !canPersist && localAutoAdapt !== null
      ? localAutoAdapt
      : prefs["autoAdaptSourcePreset"] !== false;

  const setSciencePreset = useCallback(
    (preset: SciencePresetId) => {
      if (canPersist) {
        updateUserPreferences({ sciencePreset: preset });
      } else {
        setLocalPreset(preset);
      }
    },
    [canPersist, updateUserPreferences],
  );

  const setUiMode = useCallback(
    (mode: UiMode) => {
      if (canPersist) {
        updateUserPreferences({ uiMode: mode });
      } else {
        setLocalMode(mode);
      }
    },
    [canPersist, updateUserPreferences],
  );

  const setAutoAdaptSourcePreset = useCallback(
    (enabled: boolean) => {
      if (canPersist) {
        updateUserPreferences({ autoAdaptSourcePreset: enabled });
      } else {
        setLocalAutoAdapt(enabled);
      }
    },
    [canPersist, updateUserPreferences],
  );

  return {
    sciencePreset,
    uiMode,
    autoAdaptSourcePreset,
    setSciencePreset,
    setUiMode,
    setAutoAdaptSourcePreset,
  };
}
