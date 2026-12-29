import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Tooltip from "@mui/material/Tooltip";
import { lightBlue } from "@mui/material/colors";

import {
  KnownObjectMatch,
  KnownObjectVerdict,
} from "../../ducks/moving_object_track";

// SBDB resolves a number or a bare designation, not "145755 (1996 TC37)".
export const sbdbUrl = (name: string) => {
  const bare =
    name.match(/^\((\w+)\)/)?.[1] ??
    name.replace(/\s*\([^)]*\)\s*$/, "").trim();
  const key =
    bare.match(/^(\d+[PI]?)(?:\/| [A-Z][a-z]|$)/)?.[1] ||
    bare ||
    name.replace(/[()]/g, "").trim();
  return `https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=${encodeURIComponent(key)}`;
};

export const confirmsName = (
  verdict: KnownObjectVerdict | null | undefined,
  name: string,
) => {
  if (!verdict?.verified || !verdict.known) return false;
  const match = verdict.matches[0];
  return match != null && sbdbUrl(match.name) === sbdbUrl(name);
};

const TOOLTIP_SLOT_PROPS = { tooltip: { sx: { maxWidth: "36rem" } } };

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const describe = (object: KnownObjectMatch) =>
  `${object.name} (${object.nearest_arcsec.toFixed(0)}″${
    object.rate_difference_arcsec_per_hour != null
      ? `, motion differs by ${object.rate_difference_arcsec_per_hour.toFixed(1)}″/h`
      : ""
  })`;

export const knownObjectDetails = ({
  known,
  verified,
  matches,
  nearby,
  errors,
  reason,
}: KnownObjectVerdict) => {
  const match = matches[0];
  const others = nearby?.length
    ? `Also in the field: ${nearby.slice(0, 4).map(describe).join(", ")}`
    : null;
  let lines: (string | null | undefined)[];
  // Unverified first: it outranks whatever the check thinks it found.
  if (!verified) {
    lines = [
      sentence(reason),
      errors[0] && !reason.includes(errors[0]) ? errors[0] : null,
      "Treat the track as unidentified, not as a discovery",
      others,
    ];
  } else if (known) {
    lines = [
      match
        ? `${sentence(match.reason)}${match.epochs > 1 ? `, ${match.nearest_arcsec.toFixed(0)}″ away, holding to ${match.offset_drift_arcsec.toFixed(1)}″ over ${match.epochs} epochs` : ""}${match.motion_agrees ? ", motion agrees" : ""}`
        : sentence(reason),
      "Already catalogued, do not submit as a discovery",
      others,
    ];
  } else {
    lines = [sentence(reason), others ?? "No known object within 6′"];
  }
  return lines.filter((line): line is string => Boolean(line));
};

interface KnownObjectChipProps {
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
const KnownObjectChip = ({
  verdict,
  checking = false,
}: KnownObjectChipProps) => {
  if (!verdict) {
    if (!checking) return null;
    return (
      <Chip
        size="small"
        icon={
          <CircularProgress
            size="0.7rem"
            color="inherit"
            sx={{ marginLeft: "0.4rem" }}
          />
        }
        label="checking JPL"
        title="JPL takes a few minutes to answer"
        sx={{ bgcolor: lightBlue[100], color: lightBlue[900] }}
      />
    );
  }

  const details = (
    <Box sx={{ whiteSpace: "pre-line" }}>
      {knownObjectDetails(verdict).join("\n")}
    </Box>
  );
  const match = verdict.matches[0];

  if (verdict.verified && verdict.known && match) {
    return (
      <Tooltip
        title={details}
        placement="bottom-start"
        slotProps={TOOLTIP_SLOT_PROPS}
      >
        <Chip
          size="small"
          color="error"
          component="a"
          href={sbdbUrl(match.name)}
          target="_blank"
          rel="noopener noreferrer"
          clickable
          label={`known: ${match.name.replace(/^\(([^)]*)\)$/, "$1")}`}
        />
      </Tooltip>
    );
  }

  return (
    <Tooltip
      title={details}
      placement="bottom-start"
      slotProps={TOOLTIP_SLOT_PROPS}
    >
      <Chip
        size="small"
        color={
          !verdict.verified ? "warning" : verdict.known ? "error" : "success"
        }
        label={
          !verdict.verified
            ? "JPL check failed"
            : verdict.known
              ? "known"
              : "nothing known"
        }
      />
    </Tooltip>
  );
};

export default KnownObjectChip;
