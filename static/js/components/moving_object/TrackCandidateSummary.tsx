import { useEffect, useState } from "react";

import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Typography from "@mui/material/Typography";

import {
  TrackAnalysis,
  TrackMeasurement,
  useCheckTrackKnownObjectMutation,
  useGetMovingObjectTrackQuery,
  useGetTrackKnownObjectQuery,
  useMeasureTrackCutoutsMutation,
  useMeasureTrackGeometryMutation,
} from "../../ducks/moving_object_track";
import KnownObjectChip, { sbdbUrl } from "./KnownObjectChip";
import TrackMPCSubmit, { trackDoubts } from "./TrackMPCSubmit";
import TrackVettingPanel from "./TrackVettingPanel";

export const MPC_SURVEYS = ["ZTF", "DECAM"];

interface TrackCandidateSummaryProps {
  trackId: string;
  brokerId: number;
  objId?: string;
  survey?: string | undefined;
  showId?: boolean;
}

/**
 * A linked track on a candidate, in two tiers.
 *
 * The geometry costs no broker call, so it shows for every candidate. Measuring
 * the pixels means a cutout fetch per epoch, which no scanning page can afford
 * across a screenful, so it waits until someone asks for this one.
 */
const TrackCandidateSummary = ({
  trackId,
  brokerId,
  objId,
  survey = "ZTF",
  showId = true,
}: TrackCandidateSummaryProps) => {
  const { data: track } = useGetMovingObjectTrackQuery({
    trackId,
    brokerId,
    survey,
  });
  const [measureGeometry] = useMeasureTrackGeometryMutation();
  const [measureCutouts] = useMeasureTrackCutoutsMutation();
  const [geometry, setGeometry] = useState<TrackAnalysis | null>(null);
  const [vettingOpen, setVettingOpen] = useState(false);
  const [vetting, setVetting] = useState<TrackMeasurement | null>(null);
  const [measurementFailed, setMeasurementFailed] = useState(false);
  const { data: liveKnown } = useGetTrackKnownObjectQuery(trackId);
  const known = liveKnown ?? track?.known_object;
  const [checkKnown] = useCheckTrackKnownObjectMutation();
  const [checking, setChecking] = useState(false);
  const [excluded, setExcluded] = useState<string[]>([]);

  useEffect(() => {
    if (known) setChecking(false);
  }, [known]);

  useEffect(() => {
    let alive = true;
    setGeometry(null);
    setVetting(null);
    if (!track?.detections?.length) return undefined;
    measureGeometry({
      detections: track.detections,
      broker_id: brokerId,
      survey,
    })
      .unwrap()
      .then((result) => alive && setGeometry(result))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [track, brokerId, survey, measureGeometry]);

  if (!track) return null;

  const closeVetting = () => {
    setVettingOpen(false);
    setVetting(null);
  };

  const openVetting = async () => {
    setVetting(null);
    setMeasurementFailed(false);
    setVettingOpen(true);
    if (!known && !checking) {
      setChecking(true);
      checkKnown({ trackId, broker_id: brokerId, survey })
        .unwrap()
        .catch(() => setChecking(false));
    }
    try {
      setVetting(
        await measureCutouts({
          detections: track.detections,
          broker_id: brokerId,
          survey,
        }).unwrap(),
      );
    } catch {
      if (geometry) setMeasurementFailed(true);
      else closeVetting();
    }
  };

  const analysis = vetting ?? geometry;
  const nOther = Object.values(track.other_surveys).reduce((a, b) => a + b, 0);

  const turn =
    geometry && geometry.position_angles.length > 1
      ? Math.abs(
          (geometry.position_angles[0] ?? 0) -
            (geometry.position_angles[geometry.position_angles.length - 1] ??
              0),
        )
      : null;

  return (
    <Box
      sx={{
        display: "flex",
        flexWrap: "wrap",
        gap: "0.3rem",
        alignItems: "center",
      }}
    >
      {showId && <Chip size="small" label={track.id} />}
      <Chip
        size="small"
        color={track.detections.length ? "default" : "warning"}
        label={
          nOther
            ? `${track.detections.length} ${survey} + ${nOther} from other surveys`
            : `${track.n_detections ?? "?"} det`
        }
        title={Object.entries(track.other_surveys)
          .map(([name, n]) => `${name}: ${n}`)
          .join(", ")}
      />
      <Chip
        size="small"
        color={(track.n_nights ?? 0) >= 3 ? "success" : "default"}
        label={`${track.n_nights ?? "?"} nights`}
      />
      {track.arc_days != null && (
        <Chip size="small" label={`${track.arc_days.toFixed(1)} d arc`} />
      )}
      {track.designation && (
        <Chip
          size="small"
          color="error"
          component="a"
          href={sbdbUrl(track.designation)}
          target="_blank"
          rel="noopener noreferrer"
          clickable
          label={`known: ${track.designation}`}
        />
      )}
      {track.kind && <Chip size="small" label={track.kind} />}
      {track.orbit && (
        <Chip
          size="small"
          label={`${
            track.orbit.a != null
              ? `a ${track.orbit.a.toFixed(2)} au, e ${track.orbit.e.toFixed(2)}`
              : `q ${track.orbit.q.toFixed(2)} au, e ${track.orbit.e.toFixed(2)}`
          }${track.orbit.incl != null ? `, i ${track.orbit.incl.toFixed(1)}°` : ""}`}
        />
      )}
      {track.neo_score != null && (
        <Chip
          size="small"
          color={track.neo_score >= 65 ? "primary" : "default"}
          label={`digest2 ${Math.round(track.neo_score)}`}
        />
      )}
      {track.rms_ratio != null && (
        <Chip
          size="small"
          color={
            track.rms_ratio > 3
              ? "warning"
              : track.rms_ratio <= 1
                ? "success"
                : "default"
          }
          label={`rms x${track.rms_ratio.toFixed(1)}`}
          title="Fit residual over the expected astrometric scatter"
        />
      )}
      {track.near_planet && (
        <Chip
          size="small"
          color="warning"
          label={`near ${track.near_planet}`}
        />
      )}
      {track.activity?.possible_comet && (
        <Chip
          size="small"
          color="warning"
          label="possible comet"
          title={`FWHM ${track.activity.fwhm_ratio.toFixed(2)}x the PSF, classtar ${track.activity.classtar?.toFixed(2) ?? "?"}`}
        />
      )}
      {track.flags.map((flag) => (
        <Chip key={flag} size="small" color="warning" label={flag} />
      ))}
      {turn != null && (
        <Chip size="small" label={`turns ${turn.toFixed(0)}°`} />
      )}
      {/* A residual on a three-point arc is a forced fit, so it is not shown. */}
      {geometry?.motion && geometry.motion.n_points > 4 && (
        <Chip
          size="small"
          label={`${geometry.motion.rms_arcsec.toFixed(2)}" rms`}
          title={`degree ${geometry.motion.degree} through ${geometry.motion.n_points} points`}
        />
      )}
      {track.members_withheld > 0 && (
        <Chip
          size="small"
          color="warning"
          label={`${track.members_withheld} not visible`}
          title="Detections your streams do not cover, so this arc is partial"
        />
      )}
      <KnownObjectChip verdict={known} checking={checking} />
      <Button
        size="small"
        onClick={openVetting}
        disabled={!track.detections.length}
      >
        Vet cutouts
      </Button>

      <Dialog open={vettingOpen} onClose={closeVetting} maxWidth="lg" fullWidth>
        <DialogTitle>Vetting {track.id}</DialogTitle>
        <DialogContent>
          {analysis ? (
            <TrackVettingPanel
              track={track}
              analysis={analysis}
              measurement={vetting}
              measurementFailed={measurementFailed}
              knownObject={known}
              checkingKnown={checking}
              excluded={excluded}
              onToggleExcluded={(candid) =>
                setExcluded((current) =>
                  current.includes(candid)
                    ? current.filter((c) => c !== candid)
                    : [...current, candid],
                )
              }
            />
          ) : (
            <Box
              sx={{
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: "0.75rem",
                paddingY: "4rem",
              }}
            >
              <CircularProgress />
              <Typography sx={{ fontSize: "0.8rem", color: "text.secondary" }}>
                Measuring {track.detections.length} cutouts
              </Typography>
            </Box>
          )}
        </DialogContent>
        {vetting && objId && MPC_SURVEYS.includes(survey) && (
          <DialogActions>
            <TrackMPCSubmit
              trackId={track.id}
              brokerId={brokerId}
              objId={objId}
              survey={survey}
              excludeCandids={excluded}
              doubts={trackDoubts(track, excluded)}
              designation={track.designation}
              knownObject={known}
              checkingKnown={checking}
            />
          </DialogActions>
        )}
      </Dialog>
    </Box>
  );
};

export default TrackCandidateSummary;
