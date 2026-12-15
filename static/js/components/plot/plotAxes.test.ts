import { describe, expect, it } from "bun:test";

import {
  DEFAULT_PLOT_AXES,
  isLogTimeSinceT0,
  withLogTimeSinceT0,
} from "./plotAxes";

describe("shared plot axes", () => {
  it("turns time since T0 and log time on and off together", () => {
    const on = withLogTimeSinceT0(
      { ...DEFAULT_PLOT_AXES, logFlux: true },
      true,
    );
    expect(on).toEqual({ sinceT0: true, logTime: true, logFlux: true });
    expect(isLogTimeSinceT0(on)).toBe(true);
    expect(withLogTimeSinceT0(on, false)).toEqual({
      sinceT0: false,
      logTime: false,
      logFlux: true,
    });
  });

  it("treats linear time since T0 as not log time", () => {
    expect(
      isLogTimeSinceT0({ sinceT0: true, logTime: false, logFlux: false }),
    ).toBe(false);
    expect(
      isLogTimeSinceT0({ sinceT0: false, logTime: true, logFlux: false }),
    ).toBe(false);
  });
});
