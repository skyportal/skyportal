import { useMemo } from "react";

import Skeleton from "@mui/material/Skeleton";

import { useGetBrokerObjectQuery } from "../../ducks/brokers";
import VegaPlotAlert from "./VegaPlotAlert";

interface BrokerAlertLightCurveProps {
  brokerId: number;
  objectId: string;
  // Epoch to mark with the vertical rule; defaults to the object's latest alert.
  jd?: number | undefined;
  candidates?: any[] | undefined;
}

const spansDays = (point: any) => /^\d+d$/.test(point.lane ?? "");

/**
 * Fetch an alert's full object (candidate + prv_candidates) from the broker and
 * plot its light curve with fritz's alert vega plot.
 */
const BrokerAlertLightCurve = ({
  brokerId,
  objectId,
  jd,
  candidates,
}: BrokerAlertLightCurveProps) => {
  const { data, isFetching } = useGetBrokerObjectQuery(
    { brokerId, objectId },
    { skip: Boolean(candidates) },
  );

  const { values, jd: latestJd } = useMemo(() => {
    if (candidates) {
      return {
        values: candidates.map((c) => ({ ...c, origin: "alert" })),
        jd: candidates[0]?.jd ?? null,
      };
    }
    if (!data) return { values: [] as any[], jd: null as number | null };
    // Mirror fritz's AlertPhotometryPlot: detections (prv_candidates) +
    // upper-limit non-detections + forced photometry (SNR-gated to limits).
    const SNR = 3;
    const detections = (data.prv_candidates ?? []).map((d: any) => ({
      ...d,
      origin: d.lane ?? "alert",
      stacked: spansDays(d),
    }));
    const nonDetections = (data.prv_nondetections ?? []).map((d: any) => ({
      ...d,
      magpsf: null,
      sigmapsf: null,
      origin: "alert",
    }));
    const fp = (data.fp_hists ?? []).map((d: any) => {
      const point: any = {
        ...d,
        origin: d.lane ? `fp ${d.lane}` : "fp",
        stacked: spansDays(d),
      };
      if (d.snr_psf > SNR) {
        point.magpsf = d.magpsf;
        point.sigmapsf = d.sigmapsf;
      } else {
        point.magpsf = null;
        point.sigmapsf = null;
        if (d.magpsf) point.diffmaglim = d.magpsf;
      }
      return point;
    });
    const points = [...detections, ...nonDetections, ...fp];
    const refJd = data.candidate?.jd ?? detections[0]?.jd ?? null;
    return { values: points, jd: refJd };
  }, [data, candidates]);

  const markedJd = jd ?? latestJd;

  if (isFetching) return <Skeleton variant="rounded" height="16rem" />;
  if (!values.length || markedJd == null) return null;

  return (
    <div style={{ width: "100%", height: "16rem" }}>
      <VegaPlotAlert values={values} jd={markedJd} />
    </div>
  );
};

export default BrokerAlertLightCurve;
