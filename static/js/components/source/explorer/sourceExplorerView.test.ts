import { describe, expect, test } from "bun:test";

import {
  builtinPresets,
  explorerView,
  LONG_TE_PRESET,
  mjdNow,
  recentLongTeFilters,
} from "./sourceExplorerView";

describe("Source Explorer views", () => {
  test("opens on the table when the user has a team with the explorer", () => {
    expect(explorerView(null, true)).toBe("table");
    expect(explorerView("plot", true)).toBe("plot");
    expect(explorerView("photometry", true)).toBe("photometry");
    expect(explorerView("annotations", true)).toBe("table");
  });

  test("shows only photometry statistics without such a team", () => {
    expect(explorerView(null, false)).toBe("photometry");
    expect(explorerView("plot", false)).toBe("photometry");
  });
});

describe("built-in presets", () => {
  test("offers the long tE preset only when tE and t0 columns exist", () => {
    expect(builtinPresets(["obj_id", "default.tE", "default.t0"])).toEqual([
      LONG_TE_PRESET,
    ]);
    expect(builtinPresets(["obj_id", "default.tE"])).toEqual([]);
  });

  test("selects tE above 100 days with t0 in the last three years", () => {
    expect(mjdNow(Date.UTC(1858, 10, 17))).toBeCloseTo(0, 9);
    expect(recentLongTeFilters(61095.75)).toEqual([
      { column: "default.tE", op: ">", value: "100", value2: "" },
      { column: "default.t0", op: ">=", value: "60000.0", value2: "" },
    ]);
  });
});
