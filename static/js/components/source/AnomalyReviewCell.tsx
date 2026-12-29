import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";

import {
  useGetAnomalyQueuesQuery,
  useReviewAnomalyMutation,
  type AnomalyVerdict,
} from "../../ducks/anomalyQueues";
import type { PriorityMetric } from "../../ducks/sources";

export const ANOMALY_METRIC_ORIGIN = "skyportal-anomaly-review";

const verdicts: { value: AnomalyVerdict; label: string }[] = [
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
  const [reviewAnomaly, { isLoading }] = useReviewAnomalyMutation();
  const groupId = metric.groups?.[0]?.id;
  const { data: queues } = useGetAnomalyQueuesQuery(groupId as number, {
    skip: groupId == null,
  });
  const queue = queues?.find((item) => item.metric_id === metric.id);
  const origin = `${metric.origin}:${metric.name}`;
  const review = source.annotations?.find((item) => item.origin === origin);
  const verdict = verdicts.find((item) => item.value === review?.data?.verdict);

  if (!queue || !canReview) return verdict?.label ?? null;
  if (!verdict && !source.priority_score) return null;

  return (
    <Select
      size="small"
      displayEmpty
      value={verdict?.value ?? ""}
      disabled={isLoading}
      inputProps={{ "aria-label": `Review ${source.id}`, tabIndex }}
      onChange={(event) =>
        void reviewAnomaly({
          groupId: queue.group_id,
          queueId: queue.id,
          objId: source.id,
          verdict: event.target.value as AnomalyVerdict,
        })
      }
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
