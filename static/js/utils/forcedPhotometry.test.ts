import { describe, expect, it } from "bun:test";

import { isForcedPhotometry } from "./forcedPhotometry";

describe("isForcedPhotometry", () => {
  it("covers difference, alert, reduced image and stacked origins", () => {
    expect(
      ["fp", "alert_fp", "fp_reduced", "fp_stacked", "fp_alert_stack"].every(
        isForcedPhotometry,
      ),
    ).toBe(true);
  });

  it("leaves other origins alone", () => {
    expect(["None", "", "ZTF"].some(isForcedPhotometry)).toBe(false);
    expect(isForcedPhotometry(null)).toBe(false);
    expect(isForcedPhotometry(undefined)).toBe(false);
  });
});
