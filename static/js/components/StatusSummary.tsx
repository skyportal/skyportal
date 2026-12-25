import { type ReactNode, useState } from "react";
import dayjs from "dayjs";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Popover from "@mui/material/Popover";
import Skeleton from "@mui/material/Skeleton";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";

import { formatDuration } from "../utils/format";
import SegmentedControl from "./SegmentedControl";

const HOUR_MS = 3600 * 1000;
const DAY_MS = 24 * HOUR_MS;

export const TIME_WINDOWS = [
  { key: "1h", label: "1 hour", ms: HOUR_MS },
  { key: "24h", label: "24 hours", ms: DAY_MS },
  { key: "1w", label: "1 week", ms: 7 * DAY_MS },
  { key: "30d", label: "30 days", ms: 30 * DAY_MS },
  { key: "all", label: "All", ms: Infinity },
];

// Custom ranges and "all" have no rolling cutoff.
export const windowMs = (windowKey: string) =>
  TIME_WINDOWS.find(({ key }) => key === windowKey)?.ms ?? Infinity;

export const DateTimeField = ({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string | undefined;
  onChange: (value: string | undefined) => void;
}) => (
  <TextField
    size="small"
    type="datetime-local"
    label={label}
    value={value ? dayjs(value).format("YYYY-MM-DDTHH:mm") : ""}
    onChange={(e) =>
      onChange(e.target.value ? dayjs(e.target.value).toISOString() : undefined)
    }
    slotProps={{ inputLabel: { shrink: true } }}
    sx={{ minWidth: 200 }}
  />
);

export interface DateRange {
  startDate?: string | undefined;
  endDate?: string | undefined;
}

interface TimeWindowControlProps {
  value: string;
  onChange: (windowKey: string) => void;
  // Adds a "Custom" option that edits this range (of creation by default).
  customRange?: DateRange & {
    label?: string;
    onChange: (changes: DateRange) => void;
  };
}

export const TimeWindowControl = ({
  value,
  onChange,
  customRange,
}: TimeWindowControlProps) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [customOpen, setCustomOpen] = useState(false);
  const options = [
    ...TIME_WINDOWS,
    ...(customRange ? [{ key: "custom", label: "Custom" }] : []),
  ].map(({ key, label }) => ({ value: key, label }));

  return (
    <>
      <Box ref={setAnchor} sx={{ display: "inline-flex", maxWidth: "100%" }}>
        <SegmentedControl
          value={value}
          options={options}
          onChange={(windowKey) => {
            if (windowKey === "custom") setCustomOpen(true);
            onChange(windowKey);
          }}
        />
      </Box>
      {customRange && (
        <Popover
          open={customOpen}
          anchorEl={anchor}
          onClose={() => setCustomOpen(false)}
          anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
          transformOrigin={{ vertical: "top", horizontal: "right" }}
        >
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2, p: 2 }}>
            <Typography variant="subtitle2">
              {customRange.label ?? "Created"}
            </Typography>
            <DateTimeField
              label="From"
              value={customRange.startDate}
              onChange={(startDate) => customRange.onChange({ startDate })}
            />
            <DateTimeField
              label="To"
              value={customRange.endDate}
              onChange={(endDate) => customRange.onChange({ endDate })}
            />
          </Box>
        </Popover>
      )}
    </>
  );
};

// Card title with the time-window picker on its right.
export const StatusHeader = ({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) => (
  <Box
    sx={{
      display: "flex",
      justifyContent: "space-between",
      alignItems: "center",
      flexWrap: "wrap",
      gap: 1,
    }}
  >
    <Typography variant="h6">{title}</Typography>
    {children}
  </Box>
);

export interface StatusTile {
  label: string;
  value: string;
  // undefined while loading
  count?: number | undefined;
  color?: string;
}

interface StatusTilesProps {
  tiles: StatusTile[];
  selected: string;
  onSelect: (value: string) => void;
  // Statuses summed into the "% failed" next to the proportion bar.
  failed: string[];
  // Longest duration in seconds, shown after the "% failed".
  slowest?: number | undefined;
  // Case-by-case detail of the selected tile, summarised under the bar.
  breakdown?: BreakdownItem[] | undefined;
  // Reason chip narrowing the selected tile further ("" for none).
  reason?: string;
  onReasonSelect?: (reason: string) => void;
  // Shown in place of the tiles when nothing matches.
  emptyLabel: string;
}

const StatusBar = ({
  tiles,
  failed,
  slowest,
}: {
  tiles: StatusTile[];
  failed: string[];
  slowest?: number | undefined;
}) => {
  const segments = tiles.filter(({ value, count }) => value && count);
  const total = segments.reduce((sum, { count }) => sum + count!, 0);
  if (!total || tiles.some(({ count }) => count === undefined)) return null;
  const failedCount = segments
    .filter(({ value }) => failed.includes(value))
    .reduce((sum, { count }) => sum + count!, 0);
  const failedShare = Math.round((100 * failedCount) / total);

  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
      <Box
        sx={{
          display: "flex",
          flex: 1,
          height: 8,
          borderRadius: 4,
          overflow: "hidden",
        }}
      >
        {segments.map(({ label, count, color }) => (
          <Tooltip
            key={label}
            title={`${label}: ${count} (${Math.round((100 * count!) / total)}%)`}
          >
            <Box sx={{ flex: count, bgcolor: color || "grey.400" }} />
          </Tooltip>
        ))}
      </Box>
      <Typography
        variant="caption"
        sx={{
          color: failedShare ? "error.main" : "text.secondary",
          whiteSpace: "nowrap",
        }}
      >
        {failedShare}% failed
      </Typography>
      {!!slowest && (
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ whiteSpace: "nowrap" }}
        >
          Slowest: {formatDuration(slowest)}
        </Typography>
      )}
    </Box>
  );
};

const MAX_REASONS = 6;
const MAX_DETAILS = 8;

interface BreakdownItem {
  label: string;
  count: number;
}

// Free-text statuses vary in their details ("rejected: <response body>"), so
// group them by the reason before the first ": " (URLs keep their "://").
export const reasonOf = (label: string) =>
  label.split(/:\s/)[0]!.trim() || label;

const groupByReason = (items: BreakdownItem[]) => {
  const groups: Record<string, { count: number; details: BreakdownItem[] }> =
    {};
  items.forEach((item) => {
    const reason = reasonOf(item.label);
    const group = (groups[reason] ??= { count: 0, details: [] });
    group.count += item.count;
    group.details.push(item);
  });
  return Object.entries(groups)
    .map(([reason, group]) => ({ reason, ...group }))
    .sort((a, b) => b.count - a.count);
};

// Lists a reason's variants without repeating the reason the chip shows.
const ReasonDetails = ({
  reason,
  details,
}: {
  reason: string;
  details: BreakdownItem[];
}) => (
  <Box component="ul" sx={{ m: 0, pl: 2 }}>
    {[...details]
      .sort((a, b) => b.count - a.count)
      .slice(0, MAX_DETAILS)
      .map(({ label, count }) => {
        const detail = label.slice(reason.length).replace(/^:\s*/, "") || label;
        return (
          <li key={label}>
            {count} ×{" "}
            {detail.length > 200 ? `${detail.slice(0, 200)}…` : detail}
          </li>
        );
      })}
    {details.length > MAX_DETAILS && (
      <li>{details.length - MAX_DETAILS} more variants</li>
    )}
  </Box>
);

const StatusBreakdown = ({
  title,
  items,
  selected,
  onSelect,
}: {
  title: string;
  items: BreakdownItem[];
  selected: string;
  onSelect?: ((reason: string) => void) | undefined;
}) => {
  const [expanded, setExpanded] = useState(false);
  const reasons = groupByReason(items);
  // Keep the selected reason visible when the rest fold away.
  const shown = expanded
    ? reasons
    : reasons.filter(
        ({ reason }, index) => index < MAX_REASONS || reason === selected,
      );

  return (
    <Box
      sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1 }}
    >
      <Typography variant="caption" color="text.secondary">
        {title}
      </Typography>
      {shown.map(({ reason, count, details }) => (
        <Tooltip
          key={reason}
          title={
            details.length > 1 || details[0]!.label !== reason ? (
              <ReasonDetails reason={reason} details={details} />
            ) : (
              ""
            )
          }
        >
          <Chip
            size="small"
            variant="outlined"
            color={reason === selected ? "primary" : "default"}
            aria-pressed={reason === selected}
            label={
              <>
                <strong>{count}</strong> {reason}
              </>
            }
            {...(onSelect && {
              onClick: () => onSelect(reason === selected ? "" : reason),
            })}
            sx={{
              maxWidth: "20rem",
              ...(reason === selected && {
                bgcolor: (theme) => alpha(theme.palette.primary.main, 0.12),
              }),
            }}
          />
        </Tooltip>
      ))}
      {reasons.length > MAX_REASONS && (
        <Chip
          size="small"
          label={
            expanded ? "Show less" : `+${reasons.length - MAX_REASONS} more`
          }
          onClick={() => setExpanded(!expanded)}
        />
      )}
    </Box>
  );
};

// Zero counts are hidden, except "All" (value "") and the selected status.
export const StatusTiles = ({
  tiles,
  selected,
  onSelect,
  failed,
  slowest,
  breakdown,
  reason = "",
  onReasonSelect,
  emptyLabel,
}: StatusTilesProps) =>
  !selected && tiles.find(({ value }) => !value)?.count === 0 ? (
    <Typography variant="body2" color="text.secondary">
      {emptyLabel}
    </Typography>
  ) : (
    <Box
      sx={{ display: "flex", flexDirection: "column", gap: 1, width: "100%" }}
    >
      <ToggleButtonGroup
        exclusive
        value={selected}
        onChange={(_e, value) => value !== null && onSelect(value)}
        sx={{ flexWrap: "wrap" }}
      >
        {tiles
          .filter(
            ({ value, count }) => !value || value === selected || count !== 0,
          )
          .map(({ label, value, count, color }) => (
            <ToggleButton
              key={label}
              value={value}
              aria-busy={count === undefined}
              sx={{
                flexDirection: "column",
                flex: "1 1 6rem",
                py: 0.5,
                textTransform: "none",
                "&.Mui-selected, &.Mui-selected:hover": {
                  bgcolor: (theme) => alpha(theme.palette.primary.main, 0.12),
                  boxShadow: (theme) =>
                    `inset 0 0 0 1px ${theme.palette.primary.main}`,
                },
              }}
            >
              <Typography variant="h6" sx={{ color }}>
                {count ?? <Skeleton width="2rem" />}
              </Typography>
              <Typography variant="caption">{label}</Typography>
            </ToggleButton>
          ))}
      </ToggleButtonGroup>
      <StatusBar tiles={tiles} failed={failed} slowest={slowest} />
      {selected && breakdown?.length ? (
        <StatusBreakdown
          key={selected}
          title={`${tiles.find(({ value }) => value === selected)?.label}:`}
          items={breakdown}
          selected={reason}
          onSelect={onReasonSelect}
        />
      ) : null}
    </Box>
  );
