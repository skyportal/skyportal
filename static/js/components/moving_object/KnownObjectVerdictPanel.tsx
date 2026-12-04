import ErrorOutlinedIcon from "@mui/icons-material/ErrorOutlined";
import HelpOutlinedIcon from "@mui/icons-material/HelpOutlined";
import NewReleasesOutlinedIcon from "@mui/icons-material/NewReleasesOutlined";
import Alert from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import CircularProgress from "@mui/material/CircularProgress";
import Typography from "@mui/material/Typography";

import {
  KnownObjectMatch,
  KnownObjectVerdict,
} from "../../ducks/moving_object_track";

const ALERT_SX = { fontSize: "0.8rem", paddingY: 0 };
const TITLE_SX = { fontSize: "0.85rem", marginBottom: "0.1rem" };

// SBDB resolves a number or a bare designation, not "145755 (1996 TC37)".
export const sbdbUrl = (name: string) => {
  const bare = name.replace(/\s*\([^)]*\)\s*$/, "").trim();
  const key =
    bare.match(/^(\d+[PI]?)(?:\/| [A-Z][a-z]|$)/)?.[1] ||
    bare ||
    name.replace(/[()]/g, "").trim();
  return `https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=${encodeURIComponent(key)}`;
};

const ObjectLink = ({ name }: { name: string }) => (
  <Link
    href={sbdbUrl(name)}
    target="_blank"
    rel="noopener noreferrer"
    color="inherit"
    underline="always"
  >
    {name}
  </Link>
);

const OtherKnownObjects = ({ objects }: { objects: KnownObjectMatch[] }) => {
  if (objects.length === 0) {
    return (
      <Typography sx={{ fontSize: "0.72rem", marginTop: "0.35rem" }}>
        No known object within 6′
      </Typography>
    );
  }
  return (
    <Box sx={{ marginTop: "0.35rem" }}>
      <Typography sx={{ fontSize: "0.72rem", opacity: 0.85 }}>
        Other known objects in the field, not this track:
      </Typography>
      {objects.slice(0, 4).map((object) => (
        <Typography
          key={object.name}
          sx={{ fontSize: "0.7rem", opacity: 0.75 }}
        >
          <ObjectLink name={object.name} />, {object.nearest_arcsec.toFixed(0)}″
          away
          {object.rate_difference_arcsec_per_hour != null &&
            `, motion differs by ${object.rate_difference_arcsec_per_hour.toFixed(1)}″/h`}
        </Typography>
      ))}
    </Box>
  );
};

interface KnownObjectVerdictPanelProps {
  verdict: KnownObjectVerdict | null | undefined;
  checking?: boolean;
}

/**
 * Whether this track is already a known minor planet.
 *
 * Three states, and the third is the one that matters: a check that could not
 * run must never look like one that ran and found nothing, because that is how
 * a known object gets submitted as a discovery.
 */
const KnownObjectVerdictPanel = ({
  verdict,
  checking = false,
}: KnownObjectVerdictPanelProps) => {
  if (!verdict && checking) {
    return (
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: "0.5rem",
          fontSize: "0.75rem",
          color: "text.secondary",
        }}
      >
        <CircularProgress size="0.9rem" />
        Checking JPL for a known object, which takes a few minutes
      </Box>
    );
  }

  if (!verdict) {
    return (
      <Alert severity="warning" icon={<HelpOutlinedIcon />} sx={ALERT_SX}>
        <AlertTitle sx={TITLE_SX}>Not checked</AlertTitle>
        No known-object check has been run against this track.
      </Alert>
    );
  }

  const { known, verified, matches, nearby, errors, reason } = verdict;

  // Unverified first: it outranks whatever the check thinks it found.
  if (!verified) {
    return (
      <Alert severity="warning" icon={<HelpOutlinedIcon />} sx={ALERT_SX}>
        <AlertTitle sx={TITLE_SX}>Check did not run</AlertTitle>
        {reason}
        {errors.length > 0 && (
          <Typography
            sx={{ fontSize: "0.7rem", opacity: 0.8, marginTop: "0.25rem" }}
          >
            {errors[0]}
          </Typography>
        )}
        {(nearby ?? []).length > 0 && <OtherKnownObjects objects={nearby} />}
        <Typography sx={{ fontSize: "0.75rem", marginTop: "0.35rem" }}>
          This is not a clean negative. Treat the track as unidentified, not as
          a discovery.
        </Typography>
      </Alert>
    );
  }

  if (known) {
    const match = matches[0];
    return (
      <Alert severity="error" icon={<ErrorOutlinedIcon />} sx={ALERT_SX}>
        <AlertTitle sx={TITLE_SX}>
          Recovery of{" "}
          {match ? <ObjectLink name={match.name} /> : "a known object"}
        </AlertTitle>
        {match
          ? match.reason.charAt(0).toUpperCase() + match.reason.slice(1)
          : reason}
        {match && (
          <Typography
            sx={{ fontSize: "0.72rem", opacity: 0.85, marginTop: "0.25rem" }}
          >
            {match.nearest_arcsec.toFixed(0)}&Prime; away, holding to{" "}
            {match.offset_drift_arcsec.toFixed(1)}&Prime; over {match.epochs}{" "}
            epochs
            {match.motion_agrees ? ", and the motion agrees" : ""}.
          </Typography>
        )}
        {(nearby ?? []).length > 0 && <OtherKnownObjects objects={nearby} />}
        <Typography sx={{ fontSize: "0.75rem", marginTop: "0.35rem" }}>
          Already catalogued. Do not submit as a discovery.
        </Typography>
      </Alert>
    );
  }

  return (
    <Alert severity="success" icon={<NewReleasesOutlinedIcon />} sx={ALERT_SX}>
      <AlertTitle sx={TITLE_SX}>Nothing known here</AlertTitle>
      {reason}
      <OtherKnownObjects objects={nearby ?? []} />
    </Alert>
  );
};

export default KnownObjectVerdictPanel;
