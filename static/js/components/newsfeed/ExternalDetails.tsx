import { useEffect, useRef, useState } from "react";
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

interface ExpandableTextProps {
  text: string;
  lines?: number;
  externalUrl?: string | null | undefined;
  externalLabel?: string;
}

const ExpandableText = ({
  text,
  lines = 3,
  externalUrl,
  externalLabel = "Read full note",
}: ExpandableTextProps) => {
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const textRef = useRef<HTMLParagraphElement | null>(null);
  const endsWithEllipsis = /[…]$|\.\.\.$/.test(text.trim());

  useEffect(() => {
    const el = textRef.current;
    if (!el || expanded) return;
    setOverflows(el.scrollHeight > el.clientHeight + 1);
  }, [text, lines, expanded]);

  const canExpand = overflows || expanded;
  const showExternalLink =
    Boolean(externalUrl) && endsWithEllipsis && (expanded || !overflows);

  return (
    <Box>
      <Typography
        ref={textRef}
        variant="body2"
        color="textSecondary"
        onClick={
          overflows && !expanded
            ? (event) => {
                event.stopPropagation();
                setExpanded(true);
              }
            : undefined
        }
        sx={{
          overflowWrap: "anywhere",
          ...(expanded ? {} : clamp(lines)),
          ...(overflows && !expanded ? { cursor: "pointer" } : {}),
        }}
      >
        {text}
      </Typography>
      {(canExpand || showExternalLink) && (
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, mt: 0.25 }}>
          {canExpand && (
            <Link
              component="button"
              type="button"
              variant="caption"
              underline="hover"
              onClick={(event) => {
                event.stopPropagation();
                setExpanded((prev) => !prev);
              }}
            >
              {expanded ? "Show less" : "Show more"}
            </Link>
          )}
          {showExternalLink && externalUrl && (
            <Link
              href={externalUrl}
              target="_blank"
              rel="noreferrer"
              variant="caption"
              underline="hover"
            >
              {externalLabel}
            </Link>
          )}
        </Box>
      )}
    </Box>
  );
};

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
    {gcn.summary && <ExpandableText text={gcn.summary} lines={2} />}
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
  const circularUrl = gcn.circular_id
    ? `https://gcn.nasa.gov/circulars/${gcn.circular_id}`
    : null;
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 0.5, mt: 0.75 }}>
      {gcn.tags.length > 0 && <GcnTags gcnEvent={gcn} addTags={false} />}
      {title && (
        <Typography variant="body2" sx={{ fontWeight: 600, ...clamp(2) }}>
          {title}
        </Typography>
      )}
      {gcn.submitter && (
        <Typography
          component="div"
          variant="caption"
          color="textSecondary"
          noWrap
        >
          {gcn.submitter}
        </Typography>
      )}
      {showBody && gcn.body && (
        <ExpandableText
          text={gcn.body}
          lines={3}
          externalUrl={circularUrl}
          externalLabel="Read full circular on GCN"
        />
      )}
      {showDetailLine && (
        <Typography component="div" variant="caption" color="textSecondary">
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
      <Typography
        component="div"
        variant="caption"
        color="textSecondary"
        noWrap
      >
        {astronote.authors}
      </Typography>
    )}
    {showAbstract && astronote.abstract && (
      <ExpandableText
        text={astronote.abstract}
        lines={3}
        externalUrl={astronote.url}
        externalLabel="Read full note on TNS"
      />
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
