import { describe, expect, it } from "bun:test";

import {
  allocationTriggerState,
  followupTriggerCounts,
  sortInstrumentNames,
} from "./allocationTriggerState";

describe("source allocation triggers", () => {
  it("counts live submissions, facility-queued requests, and completed observations", () => {
    const status = [
      "Submitted",
      "submitted: not all templates were submitted successfully, 1 failed",
      "pending",
      "running",
      "complete",
      "completed",
    ];
    const counts = followupTriggerCounts(
      status.map((value) => ({ allocation_id: 1, status: value })),
    );
    expect(counts.get(1)).toBe(6);
  });

  it("ignores forced photometry and requests that did not go through or are no longer active", () => {
    const statuses = [
      "pending submission",
      "pending: SALT is processing the submission",
      "rejected: all the templates failed to submit",
      "failed to submit",
      "submitted (test mode)",
      "canceled",
      "window_expired",
      "deleted from telescope queue",
      null,
    ];
    const counts = followupTriggerCounts([
      ...statuses.map((status) => ({ allocation_id: 1, status })),
      {
        allocation_id: 1,
        status: "submitted",
        payload: { request_type: "forced_photometry" },
      },
      {
        allocation_id: 2,
        status: "submitted",
        payload: { request_type: "triggered" },
      },
    ]);
    expect(counts.get(1)).toBeUndefined();
    expect(counts.get(2)).toBe(1);
  });

  it("uses a qualifying request before falling back to the manual flag", () => {
    expect(allocationTriggerState(false, 1)).toBe("triggered");
    expect(allocationTriggerState(false, 0)).toBe("passed");
    expect(allocationTriggerState(true, 0)).toBe("triggered");
    expect(allocationTriggerState(undefined, 0)).toBe("not_set");
  });
});

describe("allocation trigger chips", () => {
  it("orders instruments alphabetically, ignoring case, with numbers in order", () => {
    const names = [
      "ZTF",
      "ACIS",
      "Wendelstein 3KK",
      "sedm",
      "SEDM-FTW",
      "WINTER",
      "TAROT/TRE",
      "GHTS 10",
      "GHTS 2",
    ];
    expect(sortInstrumentNames(names)).toEqual([
      "ACIS",
      "GHTS 2",
      "GHTS 10",
      "sedm",
      "SEDM-FTW",
      "TAROT/TRE",
      "Wendelstein 3KK",
      "WINTER",
      "ZTF",
    ]);
    expect(names[0]).toBe("ZTF");
  });
});
