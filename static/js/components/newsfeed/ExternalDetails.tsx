import { Link as RouterLink } from "react-router-dom";

import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import GcnTags from "../gcn/GcnTags";
import type { ActivityAstroNote, ActivityGcn } from "../../ducks/users";

dayjs.extend(utc);

const clamp = (lines: number) => ({
  display: "-webkit-box",
  WebkitLineClamp: lines,
  WebkitBoxOrient: "vertical",
  overflow: "hidden",
  overflowWrap: "anywhere",
});

export const gcnLabel = (gcn: ActivityGcn) =>
  gcn.aliases[0] ?? dayjs.utc(gcn.dateobs).format("YYMMDD HH:mm:ss");

export const CircularLink = ({ id }: { id: number | null | undefined }) =>
  id ? (
    <Link
      href={`https://gcn.nasa.gov/circulars/${id}`}
      target="_blank"
      rel="noreferrer"
      sx={{ whiteSpace: "nowrap", fontWeight: 600 }}
    >
      GCN {id}
    </Link>
  ) : (
    "GCN circular"
  );

export const GcnDetails = ({ gcn }: { gcn: ActivityGcn }) => (
  <Box sx={{ display: "flex", flexDirection: "column", gap: 0.75, mt: 0.75 }}>
    {gcn.tags.length > 0 && <GcnTags gcnEvent={gcn} addTags={false} />}
    {gcn.summary && (
      <Typography variant="body2" color="textSecondary" sx={clamp(2)}>
        {gcn.summary}
      </Typography>
    )}
    {gcn.extractions?.map((extraction) => (
      <Typography
        key={extraction.id}
        variant="caption"
        color="textSecondary"
        sx={{ display: "flex", gap: 0.75 }}
      >
        <CircularLink id={extraction.circular_id} />
        <span>{extraction.detail}</span>
      </Typography>
    ))}
  </Box>
);

interface GcnExtractionDetailsProps {
  gcn: ActivityGcn;
  detail?: string | null | undefined;
  showBody?: boolean;
}

export const GcnExtractionDetails = ({
  gcn,
  detail,
  showBody = false,
}: GcnExtractionDetailsProps) => {
  const title = gcn.subject || detail;
  const showDetailLine = Boolean(
    detail && gcn.subject && detail !== gcn.subject && detail !== "Circex note",
  );
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5, mt: 0.75 }}>
      {gcn.tags.length > 0 && <GcnTags gcnEvent={gcn} addTags={false} />}
      {title && (
        <Typography variant="body2" sx={{ fontWeight: 600, ...clamp(2) }}>
          {title}
        </Typography>
      )}
      {gcn.submitter && (
        <Typography variant="caption" color="textSecondary" noWrap>
          {gcn.submitter}
        </Typography>
      )}
      {showBody && gcn.body && (
        <Typography variant="body2" color="textSecondary" sx={clamp(3)}>
          {gcn.body}
        </Typography>
      )}
      {showDetailLine && (
        <Typography variant="caption" color="textSecondary">
          {detail}
        </Typography>
      )}
    </Box>
  );
};

interface AstroNoteDetailsProps {
  astronote: ActivityAstroNote;
  showAbstract?: boolean;
}

export const AstroNoteDetails = ({
  astronote,
  showAbstract = false,
}: AstroNoteDetailsProps) => (
  <Box sx={{ display: "flex", flexDirection: "column", gap: 0.25, mt: 0.75 }}>
    <Typography variant="body2" sx={{ fontWeight: 600, ...clamp(2) }}>
      {astronote.title}
    </Typography>
    {astronote.authors && (
      <Typography variant="caption" color="textSecondary" noWrap>
        {astronote.authors}
      </Typography>
    )}
    {showAbstract && astronote.abstract && (
      <Typography variant="body2" color="textSecondary" sx={clamp(3)}>
        {astronote.abstract}
      </Typography>
    )}
    {astronote.matched_objs.length > 1 && (
      <Box sx={{ display: "flex", flexWrap: "wrap", columnGap: 1 }}>
        {astronote.matched_objs.map(({ obj_id }) => (
          <Link
            key={obj_id}
            component={RouterLink}
            to={`/source/${obj_id}`}
            variant="caption"
          >
            {obj_id}
          </Link>
        ))}
      </Box>
    )}
  </Box>
);
