import { describe, expect, it } from "bun:test";

import { awaitingItems } from "./AwaitingWarning";

const timestamp = new Date().toISOString();
const instrumentList = [{ id: 1, name: "ZTF" }];
const instrumentFormParams = {
  1: { formSchema: {}, formSchemaForcedPhotometry: {} },
  2: { formSchema: null, formSchemaForcedPhotometry: {} },
};

const request = {
  status: "submitted",
  created_at: timestamp,
  modified: timestamp,
  allocation: { instrument_id: 1, instrument: instrumentList[0] },
};

const forcedRequests = [
  { ...request, id: 1, payload: { request_type: "forced_photometry" } },
  {
    ...request,
    id: 2,
    status: "complete",
    payload: {},
    allocation: { instrument_id: 2, instrument: { id: 2, name: "ATLAS" } },
  },
];

describe("awaitingItems", () => {
  it("excludes tagged and legacy forced photometry requests", () => {
    const source = { followup_requests: forcedRequests };
    expect(awaitingItems(source, instrumentList, instrumentFormParams)).toEqual(
      [],
    );
  });

  it("keeps other follow-up requests and observing run assignments", () => {
    const source = {
      followup_requests: [
        ...forcedRequests,
        { ...request, id: 3, payload: { request_type: "triggered" } },
        { ...request, id: 4, payload: {} },
      ],
      assignments: [
        {
          id: 5,
          status: "complete",
          created_at: timestamp,
          modified: timestamp,
          run: { instrument_id: 1, calendar_date: timestamp.slice(0, 10) },
        },
      ],
    };

    expect(
      awaitingItems(source, instrumentList, instrumentFormParams).map(
        ({ key }) => key,
      ),
    ).toEqual(["request-3", "request-4", "assignment-5"]);
  });

  it("includes request purpose when set", () => {
    const source = {
      followup_requests: [
        { ...request, id: 6, purpose: "classification", payload: {} },
      ],
    };

    const items = awaitingItems(source, instrumentList, instrumentFormParams);
    expect(items).toHaveLength(1);
    expect(items[0]!.text).toContain("submitted, classification,");
  });
});
