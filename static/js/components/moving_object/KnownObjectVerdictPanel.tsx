import type { ReactNode } from "react";

import ErrorOutlinedIcon from "@mui/icons-material/ErrorOutlined";
import HelpOutlinedIcon from "@mui/icons-material/HelpOutlined";
import NewReleasesOutlinedIcon from "@mui/icons-material/NewReleasesOutlined";
import Alert from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import {
  KnownObjectMatch,
  KnownObjectVerdict,
} from "../../ducks/moving_object_track";

const ALERT_SX = { fontSize: "0.8rem", paddingY: 0 };
const TITLE_SX = { fontSize: "0.85rem", marginBottom: 0 };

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

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const otherObjects = (objects: KnownObjectMatch[], emptyText?: string) => {
  if (objects.length === 0) return emptyText ?? null;
  return (
    <>
      also in the field:{" "}
      {objects.slice(0, 4).map((object, i) => (
        <span key={object.name}>
          {i > 0 && ", "}
          <ObjectLink name={object.name} /> ({object.nearest_arcsec.toFixed(0)}″
          {object.rate_difference_arcsec_per_hour != null &&
            `, motion differs by ${object.rate_difference_arcsec_per_hour.toFixed(1)}″/h`}
          )
        </span>
      ))}
    </>
  );
};

interface VerdictProps {
  severity: "error" | "warning" | "success";
  icon: ReactNode;
  title: ReactNode;
  details: ReactNode[];
}

const Verdict = ({ severity, icon, title, details }: VerdictProps) => (
  <Alert severity={severity} icon={icon} sx={ALERT_SX}>
    <AlertTitle sx={TITLE_SX}>{title}</AlertTitle>
    <Typography sx={{ fontSize: "0.72rem", opacity: 0.85 }}>
      {details.filter(Boolean).map((detail, i) => (
        <span key={i}>
          {i > 0 && " · "}
          {detail}
        </span>
      ))}
    </Typography>
  </Alert>
);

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
      <Verdict
        severity="warning"
        icon={<HelpOutlinedIcon />}
        title="Not checked"
        details={["No known-object check has been run against this track"]}
      />
    );
  }

  const { known, verified, matches, nearby, errors, reason } = verdict;

  // Unverified first: it outranks whatever the check thinks it found.
  if (!verified) {
    return (
      <Verdict
        severity="warning"
        icon={<HelpOutlinedIcon />}
        title="Check did not run, so treat the track as unidentified"
        details={[sentence(reason), errors[0], otherObjects(nearby ?? [])]}
      />
    );
  }

  if (known) {
    const match = matches[0];
    return (
      <Verdict
        severity="error"
        icon={<ErrorOutlinedIcon />}
        title={
          <>
            Recovery of{" "}
            {match ? <ObjectLink name={match.name} /> : "a known object"}, do
            not submit as a discovery
          </>
        }
        details={[
          match
            ? `${sentence(match.reason)}, ${match.nearest_arcsec.toFixed(0)}″ away, holding to ${match.offset_drift_arcsec.toFixed(1)}″ over ${match.epochs} epochs${match.motion_agrees ? ", motion agrees" : ""}`
            : reason,
          otherObjects(nearby ?? []),
        ]}
      />
    );
  }

  return (
    <Verdict
      severity="success"
      icon={<NewReleasesOutlinedIcon />}
      title="Nothing known here"
      details={[
        sentence(reason),
        otherObjects(nearby ?? [], "no known object within 6′"),
      ]}
    />
  );
};

export default KnownObjectVerdictPanel;
