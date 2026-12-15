export type FollowupTriggerRequest = {
  allocation_id?: number | null;
  payload?: { request_type?: string };
  status?: string | null;
};

const activeObservationStatuses = new Set([
  "accepted",
  "complete",
  "completed",
  "executing",
  "pending",
  "queued",
  "running",
  "scheduled",
]);

export function followupTriggerCounts(requests: FollowupTriggerRequest[]) {
  const counts = new Map<number, number>();
  for (const request of requests) {
    const { allocation_id: allocationId } = request;
    if (
      allocationId == null ||
      request.payload?.request_type === "forced_photometry"
    )
      continue;

    const status = request.status?.trim().toLowerCase() ?? "";
    // LCO reports a queued observation as "pending" after submission.
    const submitted =
      /^submitted\b/.test(status) && !status.includes("(test mode)");
    if (submitted || activeObservationStatuses.has(status)) {
      counts.set(allocationId, (counts.get(allocationId) ?? 0) + 1);
    }
  }
  return counts;
}

export function allocationTriggerState(
  manual: boolean | null | undefined,
  followupCount: number,
) {
  if (followupCount > 0 || manual === true) return "triggered";
  return manual === false ? "passed" : "not_set";
}

const instrumentCollator = new Intl.Collator("en", {
  numeric: true,
  sensitivity: "base",
});

// Case-insensitive, comparing digit runs as numbers so "GHTS 2" precedes "GHTS 10".
export function sortInstrumentNames(names: string[]) {
  return [...names].sort(instrumentCollator.compare);
}
