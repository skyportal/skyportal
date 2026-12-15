import { useState, type Dispatch, type SetStateAction } from "react";

// Axis switches the source page shares between its photometry plot and X-ray panel.
export type PlotAxes = {
  sinceT0: boolean;
  logTime: boolean;
  logFlux: boolean;
};
export type PlotAxesState = [PlotAxes, Dispatch<SetStateAction<PlotAxes>>];

export const DEFAULT_PLOT_AXES: PlotAxes = {
  sinceT0: false,
  logTime: false,
  logFlux: false,
};

// The shared state when one is passed, else the component's own.
export function usePlotAxes(shared?: PlotAxesState): PlotAxesState {
  const local = useState(DEFAULT_PLOT_AXES);
  return shared ?? local;
}

// Time since T0 defaults to a log axis, so one switch sets both.
export const withLogTimeSinceT0 = (axes: PlotAxes, on: boolean): PlotAxes => ({
  ...axes,
  sinceT0: on,
  logTime: on,
});

export const isLogTimeSinceT0 = ({ sinceT0, logTime }: PlotAxes) =>
  sinceT0 && logTime;
