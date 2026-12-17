export type FollowupTriggerRequest = {
  allocation_id?: number | null;
  allocation?: { instrument_id?: number | null } | null;
  created_at?: string | null;
  payload?: { request_type?: string };
  status?: string | null;
};

export type TriggerSpectrum = {
  instrument_id?: number | null;
  observed_at?: string | null;
};

export type TriggerRun = {
  id: number;
  instrument_id?: number | null;
  calendar_date?: string | null;
  pi?: string | null;
};

export type TriggerAssignment = {
  created_at?: string | null;
  status?: string | null;
  run?: TriggerRun | null;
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

// SkyPortal timestamps are UTC, and some omit the zone.
const utcTime = (value?: string | null) =>
  value
    ? Date.parse(/(?:[zZ]|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`)
    : NaN;

// A spectrum from the instrument observed after the request or assignment was made.
function hasSpectrumSince(
  spectra: TriggerSpectrum[],
  instrumentId: number | null | undefined,
  since: string | null | undefined,
) {
  const start = utcTime(since);
  return (
    instrumentId != null &&
    !Number.isNaN(start) &&
    spectra.some(
      (spectrum) =>
        spectrum.instrument_id === instrumentId &&
        utcTime(spectrum.observed_at) >= start,
    )
  );
}

// Requests that never reached the facility or were withdrawn; data cannot come from them.
const withdrawnStatus = /fail|reject|test mode|cancel|delete/;

export function followupTriggerCounts(
  requests: FollowupTriggerRequest[],
  spectra: TriggerSpectrum[] = [],
) {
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
    const observed =
      !withdrawnStatus.test(status) &&
      hasSpectrumSince(
        spectra,
        request.allocation?.instrument_id,
        request.created_at,
      );
    if (submitted || observed || activeObservationStatuses.has(status)) {
      counts.set(allocationId, (counts.get(allocationId) ?? 0) + 1);
    }
  }
  return counts;
}

const activeAssignmentStatuses = new Set(["pending", "complete"]);

// Observing runs, by instrument, holding an assignment of this source that is
// pending, complete, or followed by a spectrum from the run's instrument.
export function assignmentTriggerRuns(
  assignments: TriggerAssignment[],
  spectra: TriggerSpectrum[] = [],
) {
  const runs = new Map<
    number,
    Map<number, { run: TriggerRun; count: number }>
  >();
  for (const { run, status, created_at: createdAt } of assignments) {
    const instrumentId = run?.instrument_id;
    if (!run || instrumentId == null) continue;
    if (
      !activeAssignmentStatuses.has(status?.trim().toLowerCase() ?? "") &&
      !hasSpectrumSince(spectra, instrumentId, createdAt)
    )
      continue;
    const byRun = runs.get(instrumentId) ?? new Map();
    const entry = byRun.get(run.id) ?? { run, count: 0 };
    entry.count += 1;
    byRun.set(run.id, entry);
    runs.set(instrumentId, byRun);
  }
  return new Map(
    Array.from(runs, ([instrumentId, byRun]) => [
      instrumentId,
      Array.from(byRun.values()),
    ]),
  );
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
