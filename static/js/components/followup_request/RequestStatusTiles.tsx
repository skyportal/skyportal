import { useEffect } from "react";

import { reasonOf, StatusTiles } from "../StatusSummary";
import { STATUS_FILTERS } from "./status";

export interface StatusCount {
  status: string;
  category: string;
  count: number;
  slowest: number | null;
}

// Categories whose statuses are always listed when selected; others only when
// they hold more than one distinct status.
const DETAILED_CATEGORIES = ["failed", "other"];

interface RequestStatusTilesProps {
  // undefined while loading
  statusCounts: StatusCount[] | undefined;
  status: string | undefined;
  statusReason: string | undefined;
  onChange: (changes: {
    status?: string | undefined;
    statusReason?: string | undefined;
  }) => void;
  emptyLabel: string;
}

const RequestStatusTiles = ({
  statusCounts,
  status,
  statusReason,
  onChange,
  emptyLabel,
}: RequestStatusTilesProps) => {
  const countOf = (category?: string) =>
    statusCounts
      ?.filter((row) => !category || row.category === category)
      .reduce((sum, row) => sum + row.count, 0);
  const selectedStatuses = (statusCounts ?? []).filter(
    ({ category }) => category === status,
  );
  const breakdown =
    status &&
    (DETAILED_CATEGORIES.includes(status) || selectedStatuses.length > 1)
      ? selectedStatuses.map((row) => ({
          label: row.status.replace(/^\s*failed:\s+/, ""),
          count: row.count,
        }))
      : undefined;

  // Drop a reason the other filters have left with no requests.
  const reasonGone =
    !!statusReason &&
    !!statusCounts &&
    !breakdown?.some(({ label }) => reasonOf(label) === statusReason);
  useEffect(() => {
    if (reasonGone) onChange({ statusReason: undefined });
  }, [reasonGone, onChange]);

  return (
    <StatusTiles
      selected={status ?? ""}
      onSelect={(value) => onChange({ status: value || undefined })}
      failed={["failed"]}
      slowest={Math.max(
        0,
        ...(statusCounts ?? []).map((row) => row.slowest ?? 0),
      )}
      breakdown={breakdown}
      reason={statusReason ?? ""}
      onReasonSelect={(value) => onChange({ statusReason: value || undefined })}
      emptyLabel={emptyLabel}
      tiles={[
        { label: "All", value: "", color: "text.primary", count: countOf() },
        ...STATUS_FILTERS.map((filter) => ({
          label: filter.label,
          value: filter.status,
          color: filter.color,
          count: countOf(filter.status),
        })),
        { label: "Other", value: "other", count: countOf("other") },
      ]}
    />
  );
};

export default RequestStatusTiles;
