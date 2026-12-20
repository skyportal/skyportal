import { useCallback, useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import MuiLink from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetSharingServicesQuery } from "../../ducks/sharingServices";
import {
  useCheckTrackKnownObjectMutation,
  useGetMovingObjectTrackQuery,
  useGetTrackKnownObjectQuery,
  useGetTrackMPCQuery,
  useSubmitTrackToMPCMutation,
} from "../../ducks/moving_object_track";
import KnownObjectChip from "./KnownObjectChip";
import { ACTIVE_STATUSES, ITFChip, trackDoubts } from "./TrackMPCSubmit";

export interface SelectedTrack {
  trackId: string;
  brokerId: number;
  objId: string;
  survey: string;
}

interface RowState {
  checked: boolean;
  eligible: boolean;
  throttled: boolean;
  reason: string;
}

// JPL blocks the whole address when it gets many requests at once.
const CHECKS_AT_ONCE = 1;
const SUBMISSIONS_AT_ONCE = 3;
const CHECK_TIMEOUT_MS = 10 * 60 * 1000;

const BatchRow = ({
  track,
  checking,
  result,
  onRemove,
  onState,
  onThrottled,
}: {
  track: SelectedTrack;
  checking: boolean;
  result: string | undefined;
  onRemove: () => void;
  onState: (trackId: string, state: RowState) => void;
  onThrottled: (trackId: string) => void;
}) => {
  const { trackId, brokerId, objId, survey } = track;
  const { data: lookup } = useGetMovingObjectTrackQuery({
    trackId,
    brokerId,
    survey,
  });
  const { data: liveVerdict } = useGetTrackKnownObjectQuery(trackId);
  const verdict = liveVerdict ?? lookup?.known_object;
  const { data: mpc } = useGetTrackMPCQuery({ trackId, brokerId, survey });
  const active = mpc?.submissions.find((s) =>
    ACTIVE_STATUSES.includes(s.mpc_status ?? ""),
  );

  const doubts = lookup ? trackDoubts(lookup) : [];

  let reason = "ready";
  if (lookup?.designation) reason = `known: ${lookup.designation}`;
  else if (active) reason = `already ${active.mpc_status}`;
  else if (doubts.length) reason = `review individually: ${doubts.join(", ")}`;
  else if (!verdict) reason = checking ? "checking JPL" : "JPL not checked";
  else if (verdict.throttled) reason = "JPL busy, check again later";
  else if (!verdict.verified) reason = "JPL check failed";
  else if (verdict.known) reason = "known to JPL";
  const eligible = reason === "ready" && Boolean(lookup) && Boolean(mpc);
  const throttled = Boolean(verdict?.throttled);
  const checked = Boolean(verdict) && !throttled;

  useEffect(() => {
    onState(trackId, { checked, eligible, throttled, reason });
  }, [trackId, checked, eligible, throttled, reason, onState]);

  useEffect(() => {
    if (verdict?.throttled) onThrottled(trackId);
  }, [verdict, trackId, onThrottled]);

  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "auto 7rem 1fr auto",
        alignItems: "center",
        gap: 1,
      }}
    >
      <Checkbox size="small" checked onChange={onRemove} sx={{ p: 0.25 }} />
      <MuiLink href={`/source/${objId}`} target="_blank" rel="noreferrer">
        {trackId}
      </MuiLink>
      <Box sx={{ display: "flex", gap: 0.5, flexWrap: "wrap" }}>
        <KnownObjectChip verdict={verdict} checking={checking} />
        <ITFChip itf={lookup?.itf} />
        {lookup?.flags.map((flag) => (
          <Chip key={flag} size="small" color="warning" label={flag} />
        ))}
      </Box>
      <Typography
        variant="body2"
        color={
          result && result !== "queued"
            ? "error"
            : eligible || result === "queued"
              ? "success.main"
              : "text.secondary"
        }
      >
        {result ?? reason}
      </Typography>
    </Box>
  );
};

interface TrackBatchProps {
  selected: SelectedTrack[];
  onRemove: (trackId: string) => void;
  onClear: () => void;
}

const TrackBatch = ({ selected, onRemove, onClear }: TrackBatchProps) => {
  const dispatch = useAppDispatch();
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Record<string, RowState>>({});
  const [queue, setQueue] = useState<string[]>([]);
  const [started, setStarted] = useState<Record<string, number>>({});
  const [now, setNow] = useState(Date.now());
  const [serviceId, setServiceId] = useState<number | "">("");
  const [submitter, setSubmitter] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState(false);
  const [checkKnown] = useCheckTrackKnownObjectMutation();
  const [submit] = useSubmitTrackToMPCMutation();

  const { data: services = [] } = useGetSharingServicesQuery(undefined, {
    skip: !open,
  });
  const mpcServices = services.filter((s) => s.enable_sharing_with_mpc);
  const onlyServiceId = mpcServices.length === 1 ? mpcServices[0]?.id : null;
  const first = selected[0];
  const { data: preview } = useGetTrackMPCQuery(
    {
      trackId: first?.trackId ?? "",
      brokerId: first?.brokerId ?? 0,
      survey: first?.survey ?? "",
      sharingServiceId: serviceId === "" ? undefined : serviceId,
    },
    { skip: !open || !first },
  );

  const defaultServiceId = preview?.sharing_service_id ?? onlyServiceId;
  useEffect(() => {
    if (serviceId === "" && defaultServiceId != null)
      setServiceId(defaultServiceId);
  }, [serviceId, defaultServiceId]);

  useEffect(() => {
    if (submitter === null && preview?.submitter)
      setSubmitter(preview.submitter);
  }, [submitter, preview?.submitter]);

  const reportRow = useCallback(
    (trackId: string, state: RowState) =>
      setRows((current) => ({ ...current, [trackId]: state })),
    [],
  );
  const stopChecks = useCallback((trackId: string) => {
    setStarted((current) => ({ ...current, [trackId]: 0 }));
    setQueue([]);
  }, []);
  const isRunning = (id: string) =>
    !rows[id]?.checked && (started[id] ?? 0) > now - CHECK_TIMEOUT_MS;
  const running = Object.keys(started).filter(isRunning).length;

  useEffect(() => {
    if (!queue.length && !running) return undefined;
    const timer = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(timer);
  }, [queue.length, running]);

  useEffect(() => {
    const next = queue.slice(0, Math.max(0, CHECKS_AT_ONCE - running));
    if (!next.length) return;
    const at = Date.now();
    setQueue((current) => current.slice(next.length));
    setStarted((current) => ({
      ...current,
      ...Object.fromEntries(next.map((id) => [id, at])),
    }));
    setNow(at);
    for (const id of next) {
      const track = selected.find((t) => t.trackId === id);
      if (!track) continue;
      checkKnown({
        trackId: id,
        broker_id: track.brokerId,
        survey: track.survey,
      })
        .unwrap()
        .catch(() => setStarted((current) => ({ ...current, [id]: 0 })));
    }
  }, [queue, running, selected, checkKnown]);

  const selectedIds = selected.map((t) => t.trackId);
  const unchecked = selectedIds.filter(
    (id) => !rows[id]?.checked && !queue.includes(id) && !isRunning(id),
  );
  const checkedCount = selectedIds.filter((id) => rows[id]?.checked).length;
  const eligible = selected.filter(
    (t) => rows[t.trackId]?.eligible && !results[t.trackId],
  );
  const checksPending = queue.length > 0 || running > 0;
  const throttled = selectedIds.some((id) => rows[id]?.throttled);

  const submitAll = async () => {
    if (serviceId === "") return;
    setSubmitting(true);
    const todo = [...eligible];
    let failed = false;
    const worker = async () => {
      for (let t = todo.shift(); t && !failed; t = todo.shift()) {
        try {
          await submit({
            trackId: t.trackId,
            sharing_service_id: serviceId,
            obj_id: t.objId,
            broker_id: t.brokerId,
            survey: t.survey,
            submitter: submitter || undefined,
            submission_type: "regular",
          }).unwrap();
          setResults((current) => ({ ...current, [t.trackId]: "queued" }));
        } catch (e: any) {
          failed = true;
          setResults((current) => ({
            ...current,
            [t.trackId]: e?.data?.message ?? "submission failed",
          }));
        }
      }
    };
    await Promise.all(Array.from({ length: SUBMISSIONS_AT_ONCE }, worker));
    setSubmitting(false);
    if (!failed)
      dispatch(
        showNotification(`${eligible.length} tracks queued for the MPC`),
      );
  };

  if (!selected.length) return null;

  return (
    <>
      <Button size="small" variant="contained" onClick={() => setOpen(true)}>
        {selected.length} selected
      </Button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="md"
        fullWidth
        keepMounted
      >
        <DialogTitle>
          {selected.length} selected tracks, {checkedCount} checked against JPL
        </DialogTitle>
        <DialogContent
          sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}
        >
          <Box sx={{ display: "flex", gap: 1, alignItems: "center", mt: 1 }}>
            <Button
              variant="outlined"
              size="small"
              disabled={!unchecked.length}
              onClick={() => setQueue((current) => [...current, ...unchecked])}
            >
              Check {unchecked.length} against JPL
            </Button>
            {checksPending && (
              <Typography variant="body2" color="text.secondary">
                {queue.length + running} checks left, one at a time
              </Typography>
            )}
          </Box>
          {throttled && !checksPending && (
            <Alert severity="warning">
              JPL is refusing requests for now. Check the remaining tracks again
              later.
            </Alert>
          )}
          {mpcServices.length === 0 ? (
            open && (
              <Alert severity="warning">
                None of your sharing services submits to the MPC.
              </Alert>
            )
          ) : (
            <Box sx={{ display: "flex", gap: 1 }}>
              <TextField
                select
                size="small"
                label="Sharing service"
                value={serviceId}
                onChange={(e) => setServiceId(Number(e.target.value))}
                sx={{ flex: 1 }}
              >
                {mpcServices.map((s) => (
                  <MenuItem key={s.id} value={s.id}>
                    {s.name}
                    {s.testing ? " (testing)" : ""}
                  </MenuItem>
                ))}
              </TextField>
              <Autocomplete
                freeSolo
                size="small"
                options={preview?.submitters ?? []}
                inputValue={submitter ?? ""}
                onInputChange={(_e, value) => setSubmitter(value)}
                sx={{ flex: 1 }}
                renderInput={(params) => (
                  <TextField {...params} label="Submitter" />
                )}
              />
            </Box>
          )}
          <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5 }}>
            {selected.map((track) => (
              <BatchRow
                key={track.trackId}
                track={track}
                checking={
                  queue.includes(track.trackId) || isRunning(track.trackId)
                }
                result={results[track.trackId]}
                onRemove={() => onRemove(track.trackId)}
                onState={reportRow}
                onThrottled={stopChecks}
              />
            ))}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClear} disabled={submitting}>
            Clear selection
          </Button>
          <Button onClick={() => setOpen(false)}>Close</Button>
          <Button
            variant="contained"
            onClick={submitAll}
            disabled={
              !eligible.length ||
              serviceId === "" ||
              checksPending ||
              submitting
            }
          >
            {submitting ? (
              <CircularProgress size="0.9rem" />
            ) : (
              `Submit ${eligible.length} to the MPC`
            )}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
};

export default TrackBatch;
