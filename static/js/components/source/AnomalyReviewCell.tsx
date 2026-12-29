import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import CheckIcon from "@mui/icons-material/Check";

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
  const annotation = source.annotations?.find((item) => item.origin === origin);
  const verdict = verdicts.find(
    (item) => item.value === annotation?.data?.verdict,
  );

  if (!queue || !canReview) return verdict?.label ?? null;
  const flag = verdict
    ? undefined
    : queue.flags?.find((item) => item.obj_id === source.id);
  if (!verdict && !flag && !source.priority_score) return null;

  const review = (value: AnomalyVerdict) =>
    void reviewAnomaly({
      groupId: queue.group_id,
      queueId: queue.id,
      objId: source.id,
      verdict: value,
    });

  const select = (
    <Select
      size="small"
      displayEmpty
      value={verdict?.value ?? ""}
      disabled={isLoading}
      inputProps={{ "aria-label": `Review ${source.id}`, tabIndex }}
      onChange={(event) => review(event.target.value as AnomalyVerdict)}
    >
      <MenuItem value="" disabled>
        {flag ? "Interesting?" : "Review"}
      </MenuItem>
      {verdicts.map(({ value, label }) => (
        <MenuItem key={value} value={value}>
          {label}
        </MenuItem>
      ))}
    </Select>
  );
  if (!flag) return select;

  return (
    <Box sx={{ py: 0.5, minWidth: 0 }}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
        {select}
        <Tooltip title="Mark as interesting">
          <span>
            <IconButton
              size="small"
              disabled={isLoading}
              tabIndex={tabIndex}
              aria-label={`Mark ${source.id} as interesting`}
              onClick={() => review("interesting")}
            >
              <CheckIcon />
            </IconButton>
          </span>
        </Tooltip>
      </Box>
      <Tooltip title={flag.text}>
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{
            display: "-webkit-box",
            WebkitLineClamp: 2,
            WebkitBoxOrient: "vertical",
            overflow: "hidden",
            whiteSpace: "normal",
          }}
        >
          {flag.author}: {flag.text}
        </Typography>
      </Tooltip>
    </Box>
  );
};

export default AnomalyReviewCell;
