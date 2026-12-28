import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import type { NewsFeedSignals } from "../../ducks/newsFeed";

type SignalValue = string | number;

const useFeedSignals = () => {
  const signals: NewsFeedSignals =
    useGetProfileQuery().data?.preferences?.["newsFeedSignals"] ?? {};
  const [updatePreferences] = useUpdateUserPreferencesMutation();

  const values = (key: keyof NewsFeedSignals): SignalValue[] =>
    signals[key] ?? [];

  const toggle = (key: keyof NewsFeedSignals, value: SignalValue) => {
    const current = values(key);
    updatePreferences({
      newsFeedSignals: {
        [key]: current.includes(value)
          ? current.filter((v) => v !== value)
          : [...current, value],
      },
    });
  };

  return { signals, values, toggle };
};

export default useFeedSignals;
