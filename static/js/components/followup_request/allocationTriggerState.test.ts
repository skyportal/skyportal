import { describe, expect, it } from "bun:test";

import {
  allocationTriggerState,
  assignmentTriggerRuns,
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

describe("triggers shown by data and observing runs", () => {
  const ghts = 1108;
  const ngps = 1117;
  const expired = {
    allocation_id: 1080,
    allocation: { instrument_id: ghts },
    created_at: "2026-11-29T22:07:51.123456",
    status: "window_expired",
  };

  it("counts a request once a spectrum from its instrument was observed after it", () => {
    const later = { instrument_id: ghts, observed_at: "2026-12-14T07:46:00" };
    expect(followupTriggerCounts([expired]).get(1080)).toBeUndefined();
    expect(followupTriggerCounts([expired], [later]).get(1080)).toBe(1);
    expect(
      followupTriggerCounts(
        [expired],
        [
          { instrument_id: ngps, observed_at: "2026-12-14T07:46:00" },
          { instrument_id: ghts, observed_at: "2026-11-20T07:46:00" },
        ],
      ).get(1080),
    ).toBeUndefined();
    for (const status of [
      "failed to submit",
      "canceled",
      "submitted (test mode)",
    ]) {
      expect(
        followupTriggerCounts([{ ...expired, status }], [later]).get(1080),
      ).toBeUndefined();
    }
  });

  it("reads timestamps without a zone as UTC", () => {
    const at = (observed_at: string) =>
      followupTriggerCounts([expired], [{ instrument_id: ghts, observed_at }]);
    expect(at("2026-11-29T17:30:00-05:00").get(1080)).toBe(1);
    expect(at("2026-11-29T16:30:00-05:00").get(1080)).toBeUndefined();
  });

  it("groups pending and complete assignments by instrument and observing run", () => {
    const run = (id: number, instrument_id = ngps) => ({
      id,
      instrument_id,
      calendar_date: "2026-11-30",
      pi: "Fremling",
    });
    const runs = assignmentTriggerRuns([
      { status: "pending", run: run(2287), created_at: "2026-11-22T00:11:00" },
      { status: "pending", run: run(2289), created_at: "2026-11-27T18:40:00" },
      { status: "complete", run: run(2289), created_at: "2026-11-27T18:41:00" },
      {
        status: "not observed",
        run: run(2300),
        created_at: "2026-11-28T00:00:00",
      },
      { status: "pending", run: { id: 2301 } },
    ]);
    expect([...runs.keys()]).toEqual([ngps]);
    expect(
      runs.get(ngps)?.map(({ run: { id }, count }) => [id, count]),
    ).toEqual([
      [2287, 1],
      [2289, 2],
    ]);
  });

  it("counts an unobserved assignment once a spectrum from its instrument arrives", () => {
    const assignment = {
      status: "not observed",
      run: { id: 2300, instrument_id: ngps },
      created_at: "2026-11-28T00:00:00",
    };
    expect(assignmentTriggerRuns([assignment]).size).toBe(0);
    expect(
      assignmentTriggerRuns(
        [assignment],
        [{ instrument_id: ngps, observed_at: "2026-12-01T05:00:00" }],
      ).get(ngps),
    ).toHaveLength(1);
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
