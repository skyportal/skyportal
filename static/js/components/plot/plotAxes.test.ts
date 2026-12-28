import { describe, expect, it } from "bun:test";

import { DEFAULT_PLOT_AXES, withLogTimeSinceT0 } from "./plotAxes";

describe("shared plot axes", () => {
  it("turns time since T0 and log time on and off together", () => {
    const on = withLogTimeSinceT0(
      { ...DEFAULT_PLOT_AXES, logFlux: true },
      true,
    );
    expect(on).toEqual({ sinceT0: true, logTime: true, logFlux: true });
    expect(withLogTimeSinceT0(on, false)).toEqual({
      sinceT0: false,
      logTime: false,
      logFlux: true,
    });
  });
});
