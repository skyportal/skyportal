import { useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import MuiLink from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { Link } from "react-router-dom";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetSharingServicesQuery } from "../../ducks/sharingServices";
import {
  ITFOutlook,
  KnownObjectVerdict,
  TrackLookup,
  useGetTrackMPCQuery,
  useSubmitTrackToMPCMutation,
} from "../../ducks/moving_object_track";

interface TrackMPCSubmitProps {
  trackId: string;
  brokerId: number;
  objId: string;
  survey: string;
  excludeCandids: string[];
  doubts: string[];
  designation: string | null;
  knownObject: KnownObjectVerdict | null | undefined;
  checkingKnown: boolean;
}

export const ACTIVE_STATUSES = ["pending", "processing", "submitted"];

export const trackDoubts = (track: TrackLookup, excluded: string[] = []) => {
  const doubts: string[] = [];
  if (track.detections.filter((d) => !excluded.includes(d.candid)).length < 2)
    doubts.push("single detection");
  if (track.flags.length) doubts.push(`flagged ${track.flags.join(", ")}`);
  if ((track.rms_ratio ?? 0) > 3)
    doubts.push(`rms x${track.rms_ratio?.toFixed(1)}`);
  return doubts;
};

const itfNote = ({ identification_refusal }: ITFOutlook) =>
  `Fewer than three nights with two detections, so the MPC will put it in its Isolated Tracklet File. ${
    identification_refusal
      ? `Fritz cannot link its nights afterwards: ${identification_refusal}.`
      : "Fritz will then link its nights as one object."
  }`;

export const ITFChip = ({ itf }: { itf: ITFOutlook | null | undefined }) =>
  itf ? (
    <Chip
      size="small"
      color="warning"
      label="goes to ITF"
      title={itfNote(itf)}
    />
  ) : null;

const SUBMISSION_TYPES = [
  { value: "regular", label: "Regular" },
  { value: "neo_candidate", label: "NEO candidate" },
  { value: "new_comet", label: "New comet" },
] as const;

type SubmissionType = (typeof SUBMISSION_TYPES)[number]["value"];

const errorMessage = (error: unknown) => {
  const e = error as { error?: string; data?: { message?: string } };
  return e?.data?.message ?? e?.error ?? "Cannot build the submission";
};

const TrackMPCSubmit = ({
  trackId,
  brokerId,
  objId,
  survey,
  excludeCandids,
  doubts: trackProblems,
  designation,
  knownObject,
  checkingKnown,
}: TrackMPCSubmitProps) => {
  const dispatch = useAppDispatch();
  const [open, setOpen] = useState(false);
  const [serviceId, setServiceId] = useState<number | "">("");
  const [submitter, setSubmitter] = useState("");
  const [draft, setDraft] = useState<string | null>(null);
  const [psv, setPsv] = useState("");
  const [submissionType, setSubmissionType] =
    useState<SubmissionType>("regular");
  const [submitAnyway, setSubmitAnyway] = useState(false);

  const { data: services = [], isLoading: servicesLoading } =
    useGetSharingServicesQuery(undefined, { skip: !open });
  const mpcServices = services.filter((s) => s.enable_sharing_with_mpc);
  const canSubmit = !servicesLoading && mpcServices.length > 0;
  const onlyServiceId = mpcServices.length === 1 ? mpcServices[0]?.id : null;

  const {
    data: preview,
    error,
    isFetching,
  } = useGetTrackMPCQuery(
    {
      trackId,
      brokerId,
      survey,
      sharingServiceId: serviceId === "" ? undefined : serviceId,
      submitter: submitter || undefined,
      excludeCandids,
    },
    { skip: !open },
  );
  const [submit, { isLoading: submitting }] = useSubmitTrackToMPCMutation();

  const defaultServiceId = preview?.sharing_service_id ?? onlyServiceId;
  useEffect(() => {
    if (serviceId === "" && defaultServiceId != null)
      setServiceId(defaultServiceId);
  }, [serviceId, defaultServiceId]);

  useEffect(() => {
    if (draft === null && preview?.submitter) setDraft(preview.submitter);
  }, [draft, preview?.submitter]);

  useEffect(() => {
    setPsv(preview?.psv ?? "");
  }, [preview?.psv]);

  const edited = Boolean(preview?.psv) && psv !== preview?.psv;

  let knownDoubt: string | null = null;
  if (designation) knownDoubt = `known: ${designation}`;
  else if (knownObject && !knownObject.verified)
    knownDoubt = "JPL check failed";
  else if (knownObject?.known) knownDoubt = "known to JPL";
  const doubts = knownDoubt ? [knownDoubt, ...trackProblems] : trackProblems;
  const jplPending = !knownObject && !designation;

  useEffect(() => {
    setSubmitAnyway(false);
  }, [knownDoubt]);

  const download = () => {
    const url = URL.createObjectURL(new Blob([psv], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${trackId}.psv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const active = preview?.submissions.find((s) =>
    ACTIVE_STATUSES.includes(s.mpc_status ?? ""),
  );
  const submitLabel = active ? "Already submitted" : `Submit as ${draft ?? ""}`;

  const onSubmit = async () => {
    if (serviceId === "") return;
    const result = await submit({
      trackId,
      sharing_service_id: serviceId,
      obj_id: objId,
      broker_id: brokerId,
      survey,
      submitter: draft || undefined,
      exclude_candids: excludeCandids,
      psv: edited ? psv : undefined,
      submission_type: submissionType,
      known_object_reviewed: Boolean(knownDoubt),
    });
    if ("error" in result) return;
    const { trk_sub } = result.data;
    dispatch(
      showNotification(
        `${trackId} queued for the MPC${trk_sub ? ` as ${trk_sub}` : ""}`,
      ),
    );
    setOpen(false);
  };

  return (
    <>
      <Button
        size="small"
        variant="contained"
        onClick={() => {
          setSubmitAnyway(false);
          setOpen(true);
        }}
      >
        Submit to MPC
      </Button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>Submit {trackId} to the MPC</DialogTitle>
        <DialogContent
          sx={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
        >
          {preview?.submissions.map((s) => (
            <Typography key={s.id} variant="body2">
              {s.created_at.slice(0, 16).replace("T", " ")}{" "}
              {s.submitter ?? s.username}: {s.mpc_status}
              {s.mpc_submission_id ? ` (${s.mpc_submission_id})` : ""}
              {s.mpc_identification_status
                ? `, ${s.mpc_identification_status}`
                : ""}
            </Typography>
          ))}
          {servicesLoading && <CircularProgress size="1.5rem" />}
          {!servicesLoading && mpcServices.length === 0 && (
            <Alert severity="warning">
              None of your sharing services submits to the MPC. Set one up on
              the{" "}
              <MuiLink component={Link} to="/sharing_services">
                sharing services page
              </MuiLink>
              .
            </Alert>
          )}
          {canSubmit && (
            <>
              <TextField
                select
                size="small"
                label="Sharing service"
                value={serviceId}
                onChange={(e) => setServiceId(Number(e.target.value))}
                sx={{ mt: "0.5rem" }}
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
                inputValue={draft ?? ""}
                onInputChange={(_e, value) => setDraft(value)}
                onChange={(_e, value) => setSubmitter(value ?? "")}
                renderInput={(params) => (
                  <TextField
                    {...params}
                    label="Submitter"
                    onBlur={() => setSubmitter(draft ?? "")}
                  />
                )}
              />
              <TextField
                select
                size="small"
                label="Type"
                value={submissionType}
                onChange={(e) =>
                  setSubmissionType(e.target.value as SubmissionType)
                }
              >
                {SUBMISSION_TYPES.map((t) => (
                  <MenuItem key={t.value} value={t.value}>
                    {t.label}
                  </MenuItem>
                ))}
              </TextField>
              {error && serviceId !== "" && (
                <Alert severity="error">{errorMessage(error)}</Alert>
              )}
              {(preview?.members_withheld ?? 0) > 0 && (
                <Alert severity="warning">
                  {preview?.members_withheld} detections you cannot see are left
                  out.
                </Alert>
              )}
              {preview?.itf && (
                <Alert severity="info">{itfNote(preview.itf)}</Alert>
              )}
              {jplPending && (
                <Alert severity="info">
                  {checkingKnown
                    ? "Waiting for JPL, this takes a few minutes"
                    : "Not checked against JPL, reopen the vetting"}
                </Alert>
              )}
              {doubts.length > 0 && (
                <Alert
                  severity="warning"
                  sx={{ alignItems: "center" }}
                  action={
                    <FormControlLabel
                      label="Submit anyway"
                      control={
                        <Checkbox
                          size="small"
                          color="warning"
                          checked={submitAnyway}
                          onChange={(e) => setSubmitAnyway(e.target.checked)}
                        />
                      }
                    />
                  }
                >
                  Doubtful track: {doubts.join(", ")}
                </Alert>
              )}
              {preview?.psv && (
                <TextField
                  multiline
                  fullWidth
                  label={edited ? "PSV (edited)" : "PSV"}
                  value={psv}
                  onChange={(e) => setPsv(e.target.value)}
                  helperText={
                    psv.includes("ZTF????") && "Named when you submit"
                  }
                  slotProps={{
                    htmlInput: {
                      spellCheck: false,
                      style: {
                        fontFamily: "monospace",
                        fontSize: "0.7rem",
                        whiteSpace: "pre",
                        overflowX: "auto",
                      },
                    },
                  }}
                />
              )}
            </>
          )}
        </DialogContent>
        <DialogActions>
          {canSubmit && edited && (
            <Button onClick={() => setPsv(preview?.psv ?? "")}>Reset</Button>
          )}
          {canSubmit && (
            <Button onClick={download} disabled={!psv}>
              Download
            </Button>
          )}
          <Button onClick={() => setOpen(false)}>Cancel</Button>
          {canSubmit && (
            <Button
              variant="contained"
              onClick={onSubmit}
              disabled={
                !psv.trim() ||
                isFetching ||
                submitting ||
                Boolean(active) ||
                jplPending ||
                (doubts.length > 0 && !submitAnyway)
              }
            >
              {submitting ? <CircularProgress size="0.9rem" /> : submitLabel}
            </Button>
          )}
        </DialogActions>
      </Dialog>
    </>
  );
};

export default TrackMPCSubmit;
