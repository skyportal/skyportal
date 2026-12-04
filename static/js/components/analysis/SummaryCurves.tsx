import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import { curveFigure } from "./summaryCard";
import type { CardBlock } from "./summaryCard";

const Plot = createPlotlyComponent(Plotly);

// Data panel of a summary card: points, curves and their bands.
const SummaryCurves = ({
  block,
}: {
  block: Extract<CardBlock, { type: "curves" }>;
}) => {
  const { data, layout } = curveFigure(block);
  return (
    <Plot
      data={data}
      layout={layout}
      useResizeHandler
      style={{ width: "100%" }}
      config={{ displaylogo: false, responsive: true } as any}
    />
  );
};

export default SummaryCurves;
