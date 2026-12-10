import { Fragment, useMemo, useState } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ArrowForwardIcon from "@mui/icons-material/ArrowForward";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import KeyboardArrowUpIcon from "@mui/icons-material/KeyboardArrowUp";
import UnfoldMoreIcon from "@mui/icons-material/UnfoldMore";
import { diffJson, diffLines } from "diff";

import { VersionSelect } from "./FilterVersionLabel";
import { newestFirst, versionInfo } from "./filterVersions";

const parse = (pipeline: any) => {
  try {
    return JSON.parse(pipeline);
  } catch {
    return null;
  }
};

type PathKey = string | number;

interface DiffRow {
  marker: string;
  text: string;
  // JSON path of the line in its own version (old for "-", new otherwise)
  path?: PathKey[] | undefined;
  pipeline?: any;
}

// Returns, for each line of 2-space pretty-printed JSON, the path of the
// value that line opens, holds or closes.
const pathTracker = () => {
  const stack: { key: PathKey | null; isArray: boolean; count: number }[] = [
    { key: null, isArray: false, count: 0 },
  ];
  const keys = () => stack.slice(2).map((frame) => frame.key as PathKey);
  return (text: string) => {
    const trimmed = text.trim();
    if (/^[}\]]/.test(trimmed)) {
      const path = keys();
      if (stack.length > 1) stack.pop();
      return path;
    }
    const top = stack[stack.length - 1]!;
    const key = top.isArray
      ? top.count
      : (trimmed.match(/^"((?:[^"\\]|\\.)*)":/)?.[1] ?? null);
    top.count += 1;
    const path = key === null ? keys() : [...keys(), key];
    if (/[{[]$/.test(trimmed)) {
      stack.push({ key, isArray: trimmed.endsWith("["), count: 0 });
    }
    return path;
  };
};

export const diffPipelines = (before: any, after: any): DiffRow[] => {
  const [a, b] = [parse(before), parse(after)];
  const asText = (pipeline: any, parsed: any) =>
    parsed ? JSON.stringify(parsed, null, 2) : String(pipeline ?? "");
  const parts =
    a && b ? diffJson(a, b) : diffLines(asText(before, a), asText(after, b));
  const rows = parts.flatMap((part) => {
    const marker = part.added ? "+" : part.removed ? "-" : " ";
    return part.value
      .replace(/\n$/, "")
      .split("\n")
      .map((text) => ({ marker, text }));
  });
  if (!Array.isArray(a) || !Array.isArray(b)) return rows;
  const [trackOld, trackNew] = [pathTracker(), pathTracker()];
  return rows.map((row) => {
    const oldPath = row.marker !== "+" ? trackOld(row.text) : undefined;
    const newPath = row.marker !== "-" ? trackNew(row.text) : undefined;
    return row.marker === "-"
      ? { ...row, path: oldPath, pipeline: a }
      : { ...row, path: newPath, pipeline: b };
  });
};

export const countChanges = (rows: DiffRow[]) =>
  rows.filter((row) => row.marker !== " ").length;

export const changesLabel = (count: number) =>
  `${count} changed line${count > 1 ? "s" : ""}`;

const CONTEXT_LINES = 3;

type Segment =
  | { kind: "hunk"; start: number; rows: DiffRow[] }
  | { kind: "gap"; start: number; rows: DiffRow[] };

const buildSegments = (rows: DiffRow[]): Segment[] => {
  const keep = rows.map((row) => row.marker !== " ");
  let last = -Infinity;
  const near = keep.map((changed, i) => {
    if (changed) last = i;
    return i - last <= CONTEXT_LINES;
  });
  last = Infinity;
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    if (keep[i]) last = i;
    if (last - i <= CONTEXT_LINES) near[i] = true;
  }
  const segments: Segment[] = [];
  rows.forEach((row, i) => {
    const kind = near[i] ? "hunk" : "gap";
    const current = segments[segments.length - 1];
    if (current?.kind === kind) current.rows.push(row);
    else segments.push({ kind, start: i, rows: [row] });
  });
  // Hiding one or two lines saves nothing: fold them into the hunk around them.
  return segments.reduce<Segment[]>((merged, segment, i) => {
    const previous = merged[merged.length - 1];
    const foldable =
      segment.kind === "gap" &&
      segment.rows.length <= 2 &&
      i < segments.length - 1;
    if (previous?.kind === "hunk" && (segment.kind === "hunk" || foldable)) {
      previous.rows.push(...segment.rows);
    } else merged.push(segment);
    return merged;
  }, []);
};

const stageName = (stage: any) =>
  stage && typeof stage === "object" ? Object.keys(stage)[0] : undefined;

// Where a change sits in the pipeline.
const describeChange = (row: DiffRow | undefined) => {
  const path = row?.path ?? [];
  const index = path[0];
  if (!row || typeof index !== "number") return null;
  const name = stageName(row.pipeline?.[index]);
  const crumbs = path.slice(2, -1).reduce<string[]>((acc, key) => {
    if (typeof key === "number" && acc.length) {
      acc[acc.length - 1] += `[${key}]`;
    } else acc.push(typeof key === "number" ? `[${key}]` : key);
    return acc;
  }, []);
  return [`Stage ${index + 1} · ${name ?? "?"}`, ...crumbs].join(" › ");
};

const GUTTER = "2.5rem";

const bandColors = (dark: boolean) => ({
  band: dark ? "rgba(56,139,253,0.1)" : "#ddf4ff",
  gutter: dark ? "rgba(56,139,253,0.25)" : "#b6e3ff",
});

const EXPAND_ICONS = {
  up: KeyboardArrowUpIcon,
  down: KeyboardArrowDownIcon,
  both: UnfoldMoreIcon,
};

// Where the next change sits, with a gutter that expands hidden lines.
const HunkBand = ({
  rows,
  onExpand,
  direction = "both",
}: {
  rows?: DiffRow[];
  onExpand: () => void;
  direction?: keyof typeof EXPAND_ICONS;
}) => {
  const ExpandIcon = EXPAND_ICONS[direction];
  // Name the change after the To version when it adds lines; a bracket closing
  // the whole pipeline has no stage, so fall back to a neighbouring line.
  const located = (marker?: string) => (row: DiffRow) =>
    typeof row.path?.[0] === "number" && (!marker || row.marker === marker);
  const location =
    rows &&
    describeChange(
      rows.find(located("+")) ??
        rows.find(located("-")) ??
        rows.find(located()),
    );
  return (
    <Box
      sx={(theme) => ({
        display: "flex",
        minHeight: "1.25rem",
        color: "text.secondary",
        bgcolor: bandColors(theme.palette.mode === "dark").band,
      })}
    >
      <Box
        sx={(theme) => ({
          width: GUTTER,
          flexShrink: 0,
          display: "flex",
          bgcolor: bandColors(theme.palette.mode === "dark").gutter,
        })}
      >
        <Tooltip title="Show unchanged lines" placement="right">
          <Box
            component="button"
            type="button"
            aria-label="Show unchanged lines"
            onClick={onExpand}
            sx={{
              flex: 1,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              border: 0,
              bgcolor: "transparent",
              color: "inherit",
              cursor: "pointer",
              "&:hover": { bgcolor: "primary.main", color: "common.white" },
            }}
          >
            <ExpandIcon sx={{ fontSize: "0.9rem" }} />
          </Box>
        </Tooltip>
      </Box>
      {location && (
        <Box component="span" sx={{ flex: 1, alignSelf: "center", px: 1 }}>
          {location}
        </Box>
      )}
    </Box>
  );
};

const Line = ({ row }: { row: DiffRow }) => (
  <Box
    sx={(theme) => {
      const dark = theme.palette.mode === "dark";
      return {
        display: "flex",
        ...(row.marker === "+" && {
          bgcolor: dark ? "rgba(46,160,67,0.3)" : "#e6ffec",
        }),
        ...(row.marker === "-" && {
          bgcolor: dark ? "rgba(248,81,73,0.3)" : "#ffebe9",
        }),
      };
    }}
  >
    <Box
      component="span"
      sx={{
        userSelect: "none",
        opacity: 0.6,
        width: GUTTER,
        flexShrink: 0,
        textAlign: "center",
      }}
    >
      {row.marker}
    </Box>
    <Box component="span" sx={{ px: 1 }}>
      {row.text}
    </Box>
  </Box>
);

export const DiffLines = ({ rows }: { rows: DiffRow[] }) => {
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const segments = useMemo(() => buildSegments(rows), [rows]);
  const changed = countChanges(rows) > 0;
  const isHidden = (segment?: Segment) =>
    segment?.kind === "gap" &&
    segment.rows.length > 2 &&
    !expanded.has(segment.start);
  const expand = (segment: Segment) => () =>
    setExpanded((current) => new Set(current).add(segment.start));

  return (
    <Box
      sx={{
        fontFamily: "monospace",
        fontSize: "0.8rem",
        whiteSpace: "pre-wrap",
        wordBreak: "break-word",
        border: 1,
        borderColor: "divider",
        borderRadius: 1,
        maxHeight: "60vh",
        overflowY: "auto",
      }}
    >
      {!changed && rows.map((row, i) => <Line key={i} row={row} />)}
      {changed &&
        segments.map((segment, i) => {
          if (segment.kind === "gap") {
            // A hidden gap is expanded from the band of the change below it.
            if (!isHidden(segment)) {
              return segment.rows.map((row, j) => (
                <Line key={segment.start + j} row={row} />
              ));
            }
            return i === segments.length - 1 ? (
              <HunkBand
                key={segment.start}
                onExpand={expand(segment)}
                direction="down"
              />
            ) : null;
          }
          const previous = segments[i - 1];
          return (
            <Box key={segment.start}>
              {/* The band stands in for the hidden lines, so it goes once they show. */}
              {previous && isHidden(previous) && (
                <HunkBand
                  rows={segment.rows}
                  onExpand={expand(previous)}
                  direction={i === 1 ? "up" : "both"}
                />
              )}
              {segment.rows.map((row, j) => (
                <Line key={segment.start + j} row={row} />
              ))}
            </Box>
          );
        })}
    </Box>
  );
};

const DiffStat = ({ added, removed }: { added: number; removed: number }) => {
  const share = (added / (added + removed)) * 100;
  return (
    <Tooltip
      title={`${added} line${added === 1 ? "" : "s"} added, ${removed} removed`}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 1,
          fontFamily: "monospace",
          fontWeight: 600,
          fontSize: "0.875rem",
        }}
      >
        <Box component="span" sx={{ color: "success.main" }}>
          {`+${added}`}
        </Box>
        <Box component="span" sx={{ color: "error.main" }}>
          {`−${removed}`}
        </Box>
        <Box
          sx={{
            display: "flex",
            gap: "2px",
            width: 48,
            height: 6,
            borderRadius: 3,
            overflow: "hidden",
          }}
        >
          {added > 0 && (
            <Box sx={{ width: `${share}%`, bgcolor: "success.main" }} />
          )}
          {removed > 0 && <Box sx={{ flex: 1, bgcolor: "error.main" }} />}
        </Box>
      </Box>
    </Tooltip>
  );
};

interface FilterVersionDiffProps {
  versions: any[];
  activeFid?: string;
  altdata?: any;
}

const FilterVersionDiff = ({
  versions,
  activeFid,
  altdata,
}: FilterVersionDiffProps) => {
  const [open, setOpen] = useState(false);
  const validations = altdata?.boom?.validations;

  const ordered = useMemo(() => newestFirst(versions), [versions]);
  const defaultTo = activeFid || ordered[0]?.fid || "";
  const defaultFrom =
    ordered.find((v) => v.fid !== defaultTo)?.fid ?? defaultTo;
  const [fromFid, setFromFid] = useState<string | null>(null);
  const [toFid, setToFid] = useState<string | null>(null);
  const from = fromFid ?? defaultFrom;
  const to = toFid ?? defaultTo;

  const rows = useMemo(() => {
    const pipeline = (fid: string) =>
      ordered.find((v) => v.fid === fid)?.pipeline;
    return diffPipelines(pipeline(from), pipeline(to));
  }, [ordered, from, to]);

  const added = rows.filter((row) => row.marker === "+").length;
  const removed = rows.filter((row) => row.marker === "-").length;

  if (ordered.length < 2) return null;

  return (
    <>
      <Button
        variant="outlined"
        startIcon={<CompareArrowsIcon />}
        onClick={() => setOpen(true)}
      >
        Compare versions
      </Button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="lg"
        fullWidth
      >
        <DialogTitle>Compare filter versions</DialogTitle>
        {/* MUI drops the top padding after a title, which clips the select labels. */}
        <DialogContent sx={{ "&&": { pt: 1 } }}>
          <Box
            sx={{
              display: "flex",
              alignItems: "flex-start",
              columnGap: 1.5,
              rowGap: 1,
              flexWrap: "wrap",
              mb: 1.5,
            }}
          >
            {(
              [
                ["From", from, setFromFid],
                ["To", to, setToFid],
              ] as const
            ).map(([selectLabel, value, setValue], i) => {
              const { comment, created_by: author } = versionInfo(
                altdata,
                value,
              );
              return (
                <Fragment key={selectLabel}>
                  {i > 0 && (
                    <ArrowForwardIcon
                      fontSize="small"
                      sx={{ mt: 1.25, color: "text.secondary" }}
                    />
                  )}
                  <Box sx={{ width: "20rem", maxWidth: "100%" }}>
                    <VersionSelect
                      label={selectLabel}
                      value={value}
                      versions={ordered}
                      onChange={setValue}
                      altdata={altdata}
                      activeFid={activeFid}
                      minWidth="100%"
                    />
                    <Typography
                      variant="caption"
                      component="div"
                      color="text.secondary"
                      sx={{ mt: 0.5, px: 0.25, whiteSpace: "pre-wrap" }}
                    >
                      {comment || <i>No comment</i>}
                      {author && ` (by ${author})`}
                    </Typography>
                  </Box>
                </Fragment>
              );
            })}
            <Box
              sx={{
                ml: "auto",
                height: 40,
                display: "flex",
                alignItems: "center",
              }}
            >
              {added + removed === 0 ? (
                <Chip size="small" label="Identical" />
              ) : (
                <DiffStat added={added} removed={removed} />
              )}
            </Box>
          </Box>
          {validations?.[to]?.message && (
            <Typography variant="body2" color="text.secondary" gutterBottom>
              {`Validation of ${to}: ${validations[to].message}`}
            </Typography>
          )}
          <DiffLines key={`${from}-${to}`} rows={rows} />
        </DialogContent>
      </Dialog>
    </>
  );
};

export default FilterVersionDiff;
