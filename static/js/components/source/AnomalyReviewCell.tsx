import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";

import { useAddAnnotationMutation } from "../../ducks/source";
import { sourcesApi, type PriorityMetric } from "../../ducks/sources";
import { useAppDispatch } from "../../types/hooks";

export const ANOMALY_METRIC_ORIGIN = "skyportal-anomaly-review";

const verdicts = [
  { value: "interesting", label: "Interesting" },
  { value: "routine", label: "Routine" },
  { value: "skip", label: "Skip" },
];

interface Props {
  source: {
    id: string;
    priority_score?: unknown;
    annotations?: { origin: string; data?: { verdict?: string } }[];
  };
  metric: PriorityMetric;
  canReview: boolean;
  tabIndex: number;
}

const AnomalyReviewCell = ({ source, metric, canReview, tabIndex }: Props) => {
  const dispatch = useAppDispatch();
  const [addAnnotation, { isLoading }] = useAddAnnotationMutation();
  const group = metric.groups?.[0];
  const origin = `${metric.origin}:${metric.name}`;
  const review = source.annotations?.find((item) => item.origin === origin);
  const verdict = verdicts.find((item) => item.value === review?.data?.verdict);

  if (verdict) return verdict.label;
  if (!group || !canReview || !source.priority_score) return null;

  const submitReview = async (value: string) => {
    try {
      await addAnnotation({
        sourceID: source.id,
        formData: { origin, group_ids: [group.id], data: { verdict: value } },
      }).unwrap();
    } catch {
      // The base query displays the error, including a concurrent review.
    }
    dispatch(sourcesApi.util.invalidateTags(["Sources"]));
  };

  return (
    <Select
      size="small"
      displayEmpty
      value=""
      disabled={isLoading}
      inputProps={{ "aria-label": `Review ${source.id}`, tabIndex }}
      onChange={(event) => void submitReview(event.target.value)}
    >
      <MenuItem value="" disabled>
        Review
      </MenuItem>
      {verdicts.map(({ value, label }) => (
        <MenuItem key={value} value={value}>
          {label}
        </MenuItem>
      ))}
    </Select>
  );
};

export default AnomalyReviewCell;
