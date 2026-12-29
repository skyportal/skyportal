import { useState } from "react";
import { Link } from "react-router-dom";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";

import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AddIcon from "@mui/icons-material/Add";
import DeleteIcon from "@mui/icons-material/Delete";
import EditIcon from "@mui/icons-material/Edit";

import {
  useCreateAnomalyQueueMutation,
  useDeleteAnomalyQueueMutation,
  useGetAnomalyQueuesQuery,
  useUpdateAnomalyQueueMutation,
  type AnomalyQueue,
} from "../../ducks/anomalyQueues";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const DEFAULT_DAYS = 90;

const queueStatus = (queue: AnomalyQueue) => {
  if (!queue.active) return "Off";
  if (!queue.last_run) return "Scoring…";
  const updated = dayjs.utc(queue.last_run).fromNow();
  if (queue.last_error) return `${queue.last_error} Last tried ${updated}.`;
  const count = queue.num_scored ?? 0;
  return `${count} source${count === 1 ? "" : "s"} to review, updated ${updated}`;
};

const QueueDialog = ({
  groupId,
  queue,
  onClose,
}: {
  groupId: number;
  queue: AnomalyQueue | null;
  onClose: () => void;
}) => {
  const { data: instruments = [] } = useGetInstrumentsQuery();
  const [createQueue, { isLoading: isCreating }] =
    useCreateAnomalyQueueMutation();
  const [updateQueue, { isLoading: isUpdating }] =
    useUpdateAnomalyQueueMutation();
  const [instrumentId, setInstrumentId] = useState<number | null>(
    queue?.instrument_id ?? null,
  );
  const [bands, setBands] = useState<string[]>(queue?.bands ?? []);
  const [days, setDays] = useState(String(queue?.days ?? DEFAULT_DAYS));

  const options = instruments
    .filter((instrument) => instrument.filters?.length)
    .sort((a, b) => a.name.localeCompare(b.name));
  const instrument = options.find((item) => item.id === instrumentId) ?? null;
  const window = Number(days);
  const valid =
    instrumentId != null &&
    bands.length > 0 &&
    Number.isInteger(window) &&
    window >= 1 &&
    window <= 3650;

  const handleSave = async () => {
    if (instrumentId == null) return;
    const body = { instrument_id: instrumentId, bands, days: window };
    const { error } = queue
      ? await updateQueue({ groupId, queueId: queue.id, body })
      : await createQueue({ groupId, body });
    if (!error) onClose();
  };

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <DialogTitle>
        {queue ? "Edit anomaly queue" : "New anomaly queue"}
      </DialogTitle>
      <DialogContent>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2, mt: 1 }}>
          <Autocomplete
            options={options}
            value={instrument}
            getOptionLabel={(option) => option.name}
            getOptionKey={(option) => option.id as number}
            onChange={(_event, value) => {
              setInstrumentId(value?.id ?? null);
              setBands([]);
            }}
            renderInput={(params) => (
              <TextField {...params} label="Instrument" />
            )}
          />
          <Autocomplete
            multiple
            disableCloseOnSelect
            options={(instrument?.filters ?? []) as string[]}
            value={bands}
            disabled={!instrument}
            onChange={(_event, value) => setBands(value)}
            renderInput={(params) => <TextField {...params} label="Bands" />}
          />
          <TextField
            label="Days to look back"
            type="number"
            value={days}
            onChange={(event) => setDays(event.target.value)}
            helperText="Sources need detections on at least five epochs in this window."
          />
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          primary
          onClick={handleSave}
          disabled={!valid || isCreating || isUpdating}
        >
          Save
        </Button>
      </DialogActions>
    </Dialog>
  );
};

const GroupAnomalyQueues = ({ groupId }: { groupId: number }) => {
  const { data: queues = [] } = useGetAnomalyQueuesQuery(groupId);
  const [updateQueue] = useUpdateAnomalyQueueMutation();
  const [deleteQueue] = useDeleteAnomalyQueueMutation();
  // null: closed, "new": creating, otherwise the queue being edited
  const [editing, setEditing] = useState<AnomalyQueue | "new" | null>(null);
  const [toDelete, setToDelete] = useState<AnomalyQueue | null>(null);

  const handleDelete = async () => {
    if (toDelete) await deleteQueue({ groupId, queueId: toDelete.id });
    setToDelete(null);
  };

  return (
    <Paper
      variant="outlined"
      sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1.5 }}
      data-testid="anomalyQueues"
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 2 }}>
        <Box sx={{ flex: 1 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: "bold" }}>
            Anomaly review
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Ranks the group&apos;s recent sources by how unusual their light
            curves are, and learns from the group&apos;s reviews.
          </Typography>
        </Box>
        <Button endIcon={<AddIcon />} onClick={() => setEditing("new")}>
          New queue
        </Button>
      </Box>
      {queues.map((queue) => {
        const name = `${queue.instrument_name} ${queue.bands.join(", ")}`;
        return (
          <Box
            key={queue.id}
            sx={{ display: "flex", alignItems: "center", gap: 1 }}
            data-testid={`anomalyQueue${queue.id}`}
          >
            <Switch
              checked={queue.active}
              onChange={(event) =>
                void updateQueue({
                  groupId,
                  queueId: queue.id,
                  body: { active: event.target.checked },
                })
              }
              slotProps={{ input: { "aria-label": `Turn on ${name}` } }}
            />
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="body1">
                {name}, last {queue.days} days
              </Typography>
              <Typography
                variant="body2"
                color={
                  queue.active && queue.last_error ? "error" : "text.secondary"
                }
              >
                {queueStatus(queue)}
              </Typography>
            </Box>
            {queue.metric_id != null && (
              <Link to={`/sources?priorityMetricId=${queue.metric_id}`}>
                Review
              </Link>
            )}
            <Tooltip title="Edit">
              <IconButton
                size="small"
                aria-label={`Edit ${name}`}
                onClick={() => setEditing(queue)}
              >
                <EditIcon />
              </IconButton>
            </Tooltip>
            <Tooltip title="Delete">
              <IconButton
                size="small"
                aria-label={`Delete ${name}`}
                onClick={() => setToDelete(queue)}
              >
                <DeleteIcon />
              </IconButton>
            </Tooltip>
          </Box>
        );
      })}
      {editing && (
        <QueueDialog
          groupId={groupId}
          queue={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDeletionDialog
        deleteFunction={handleDelete}
        dialogOpen={toDelete !== null}
        closeDialog={() => setToDelete(null)}
        resourceName="anomaly queue"
        message="The group's verdicts stay on the sources as annotations, but a new queue will not use them. To pause this queue, turn it off instead."
      />
    </Paper>
  );
};

export default GroupAnomalyQueues;
