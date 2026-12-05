import Plotly from "plotly.js-basic-dist";
import createPlotlyComponent from "react-plotly.js/factory";

import { useGetConfigQuery } from "../../ducks/config";
import { useGetSourcePhotometryMinimalQuery } from "../../ducks/photometry_minimal";
import { useFetchSourceSpectraQuery } from "../../ducks/spectra";
import { curveFigure, withSourceData } from "./summaryCard";
import type { CardBlock } from "./summaryCard";

const Plot = createPlotlyComponent(Plotly);

// Data panel of a summary card: points, curves and their bands, over the
// source's own data when the block asks for it.
const SummaryCurves = ({
  block,
  objId,
}: {
  block: Extract<CardBlock, { type: "curves" }>;
  objId?: string;
}) => {
  // Same arguments as the source page, so the data is read from its cache.
  const { data: photometry } = useGetSourcePhotometryMinimalQuery(
    objId as string,
    { skip: !objId || block.overlay !== "photometry" },
  );
  const { data: spectra } = useFetchSourceSpectraQuery(
    { id: objId as string },
    { skip: !objId || block.overlay !== "spectrum" },
  );
  const { data: config } = useGetConfigQuery() as { data: any };
  const { data, layout } = curveFigure(
    withSourceData(block, { photometry, spectra }, config?.bandpassesColors),
  );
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
