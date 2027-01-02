import { useEffect, useRef } from "react";
import embedVega from "../plot/vegaEmbed";

// Consistent color palette for photometric bands across surveys
const BAND_COLOR_SCALE = {
  domain: [
    "u",
    "g",
    "r",
    "i",
    "z",
    "y",
    "beta",
    "rho",
    "askap-855MHz",
    "askap-887MHz",
    "askap-943MHz",
    "askap-1367MHz",
    "askap-1655MHz",
    "F062",
    "F087",
    "F106",
    "F129",
    "F146",
    "F158",
    "F184",
    "F213",
    "F070W",
    "F090W",
    "F115W",
    "F150W",
    "F200W",
    "F277W",
    "F356W",
    "F444W",
    "F140M",
    "F162M",
    "F182M",
    "F210M",
    "F250M",
    "F300M",
    "F335M",
    "F360M",
    "F410M",
    "F430M",
    "F460M",
    "F480M",
  ],
  range: [
    "#7B2D8B",
    "#28a745",
    "#dc3545",
    "#f3dc11",
    "#ff8c00",
    "#8B4513",
    "#4B9CD3",
    "#D71F26",
    "#8E24AA",
    "#1E88E5",
    "#00897B",
    "#FB8C00",
    "#C62828",
    "#3F51B5",
    "#1E88E5",
    "#00ACC1",
    "#43A047",
    "#9E9E9E",
    "#FDD835",
    "#FB8C00",
    "#B71C1C",
    "#3F51B5",
    "#1E88E5",
    "#00ACC1",
    "#43A047",
    "#FDD835",
    "#FB8C00",
    "#E53935",
    "#B71C1C",
    "#26A69A",
    "#7CB342",
    "#C0CA33",
    "#FFB300",
    "#F57C00",
    "#F4511E",
    "#D81B60",
    "#AD1457",
    "#8E24AA",
    "#6D4C41",
    "#5E35B1",
    "#4E342E",
  ],
};

const OTHER_BAND_COLOR = "#9E9E9E";

const bandColor = (values: any): any => {
  const color: any = {
    field: "band",
    type: "nominal",
    scale: BAND_COLOR_SCALE,
  };
  if (!Array.isArray(values)) return color;
  const bands = new Set(values.map((v: any) => v.band).filter(Boolean));
  const { domain, range } = BAND_COLOR_SCALE;
  const others = [...bands].filter((band) => !domain.includes(band));
  // Vega does not draw points of a band that the scale has no color for.
  color.scale = {
    domain: [...domain, ...others],
    range: [...range, ...others.map(() => OTHER_BAND_COLOR)],
  };
  color.legend = {
    values: [...domain.filter((band) => bands.has(band)), ...others],
  };
  return color;
};

const spec = (url: any, values: any, jd: any): any => {
  const color = bandColor(values);
  const specJSON: any = {
    $schema: "https://vega.github.io/schema/vega-lite/v6.2.0.json",
    width: "container",
    height: "container",
    autosize: {
      type: "fit",
      resize: true,
    },
    background: "transparent",
    layer: [
      // Render error bars
      {
        selection: {
          filterErrBars: {
            type: "multi",
            fields: ["band"],
            bind: "legend",
          },
        },
        transform: [
          { filter: "datum.magpsf != null && datum.sigmapsf != null" },
          { calculate: "datum.magpsf - datum.sigmapsf", as: "magMin" },
          { calculate: "datum.magpsf + datum.sigmapsf", as: "magMax" },
        ],
        mark: {
          type: "rule",
          size: 2,
        },
        encoding: {
          x: {
            field: "jd",
            type: "quantitative",
            scale: { zero: false },
          },
          y: {
            field: "magMin",
            type: "quantitative",
            scale: { zero: false, reverse: true },
          },
          y2: {
            field: "magMax",
            type: "quantitative",
          },
          color,
          opacity: {
            condition: { selection: "filterErrBars", value: 1 },
            value: 0,
          },
        },
      },

      // Render detections
      {
        selection: {
          filterMags: {
            type: "multi",
            fields: ["band"],
            bind: "legend",
          },
          grid: {
            name: "grid",
            type: "interval",
            bind: "scales",
          },
        },
        mark: {
          type: "point",
          shape: "circle",
          filled: true,
          size: 100,
        },
        transform: [
          {
            calculate:
              "join([format(datum.magpsf, '.2f'), ' ± ', format(datum.sigmapsf, '.2f'), ' (ab)'], '')",
            as: "magAndErr",
          },
        ],
        encoding: {
          x: {
            field: "jd",
            type: "quantitative",
            scale: { zero: false },
          },
          y: {
            field: "magpsf",
            type: "quantitative",
            scale: { zero: false, reverse: true },
            axis: { title: "mag" },
          },
          color,
          // Stacks are hollow.
          stroke: { ...color, legend: null },
          fillOpacity: {
            condition: { test: "datum.stacked", value: 0 },
            value: 1,
          },
          tooltip: [
            { field: "magAndErr", title: "mag", type: "nominal" },
            { field: "band", type: "nominal" },
            { field: "jd", type: "quantitative" },
            { field: "diffmaglim", type: "quantitative", format: ".2f" },
            { field: "origin", type: "ordinal" },
          ],
          opacity: {
            condition: { selection: "filterMags", value: 1 },
            value: 0,
          },
        },
      },

      // Render limiting mags (non-detections)
      {
        transform: [{ filter: "datum.magpsf == null" }],
        selection: {
          filterLimitingMags: {
            type: "multi",
            fields: ["band"],
            bind: "legend",
          },
        },
        mark: {
          type: "point",
          shape: "triangle-down",
          size: 60,
        },
        encoding: {
          x: {
            field: "jd",
            type: "quantitative",
            scale: { zero: false },
          },
          y: {
            field: "diffmaglim",
            type: "quantitative",
          },
          color,
          tooltip: [
            { field: "band", type: "nominal" },
            { field: "jd", type: "quantitative" },
            { field: "diffmaglim", type: "quantitative", format: ".2f" },
          ],
          opacity: {
            condition: { selection: "filterLimitingMags", value: 0.3 },
            value: 0,
          },
        },
      },

      // Vertical rule marking the selected alert's JD
      {
        data: { values: [{}] },
        mark: { type: "rule", strokeDash: [4, 4], size: 1.5, opacity: 0.6 },
        encoding: {
          x: {
            datum: jd,
            type: "quantitative",
          },
        },
      },
    ],
  };

  if (url) {
    specJSON.data = {
      url,
      format: {
        type: "json",
        property: "data.prv_candidates",
      },
    };
  } else {
    specJSON.data = { values };
  }
  return specJSON;
};

interface VegaPlotProps {
  dataUrl?: any;
  values?: any;
  jd: number;
}

const VegaPlot = ({ dataUrl = null, values = null, jd }: VegaPlotProps) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<any>(null);

  useEffect(() => {
    let cancelled = false;
    const container = containerRef.current;

    const renderPlot = async () => {
      if (!container || (!dataUrl && !values)) {
        return;
      }
      // Finalize the previous view to release its DOM nodes and event handlers.
      if (viewRef.current) {
        viewRef.current.finalize();
        viewRef.current = null;
      }
      const result = await embedVega(container, spec(dataUrl, values, jd), {
        actions: false,
      });
      if (cancelled) {
        result?.view?.finalize();
        return;
      }
      viewRef.current = result?.view || null;
    };

    renderPlot();

    return () => {
      cancelled = true;
      if (viewRef.current) {
        viewRef.current.finalize();
        viewRef.current = null;
      }
      if (container) {
        container.innerHTML = "";
      }
    };
  }, [dataUrl, values, jd]);

  if (!dataUrl && !values) {
    return null;
  }
  return <div ref={containerRef} style={{ width: "100%", height: "100%" }} />;
};

export default VegaPlot;
