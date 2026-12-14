import React from "react";
import PropTypes from "prop-types";
import Typography from "@mui/material/Typography";
import createPlotlyComponent from "react-plotly.js/factory";
import Plotly from "../../plot/plotlyScatter3d";

const Plot = createPlotlyComponent(Plotly);
const BOOLEAN_COLORS = {
  true: "#1f77b4",
  false: "#ff7f0e",
};
const CATEGORICAL_COLORS = [
  "#2a6f97",
  "#468faf",
  "#61a5c2",
  "#89c2d9",
  "#bde0fe",
];
const MAX_CATEGORICAL_COLOR_GROUPS = 5;

function SourceExplorerPlot({
  columns,
  data,
  xColumn,
  yColumn,
  colorColumn,
  colorType,
  xErrorColumn,
  yErrorColumn,
  logX,
  logY,
  axisState,
  onAxisStateChange,
}) {
  if (!columns.length || !data.length || !xColumn || !yColumn) {
    return (
      <Typography variant="body2" sx={{ p: 2 }}>
        Choose numeric columns to render the scatter plot.
      </Typography>
    );
  }

  const xIndex = columns.indexOf(xColumn);
  const yIndex = columns.indexOf(yColumn);
  const objIndex = columns.indexOf("obj_id");
  const colorIndex = colorColumn ? columns.indexOf(colorColumn) : -1;
  const xErrorIndex = xErrorColumn ? columns.indexOf(xErrorColumn) : -1;
  const yErrorIndex = yErrorColumn ? columns.indexOf(yErrorColumn) : -1;

  const filteredRows = data.filter((row) => {
    if (xErrorIndex >= 0) {
      const value = row[xErrorIndex];
      if (value == null || Number.isNaN(Number(value))) {
        return false;
      }
    }
    if (yErrorIndex >= 0) {
      const value = row[yErrorIndex];
      if (value == null || Number.isNaN(Number(value))) {
        return false;
      }
    }
    return true;
  });

  const x = filteredRows.map((row) => row[xIndex]);
  const y = filteredRows.map((row) => row[yIndex]);
  const objIds = filteredRows.map((row) => row[objIndex]);
  const xErrors =
    xErrorIndex >= 0 ? filteredRows.map((row) => Number(row[xErrorIndex])) : [];
  const yErrors =
    yErrorIndex >= 0 ? filteredRows.map((row) => Number(row[yErrorIndex])) : [];

  let traces = [
    {
      type: "scattergl",
      mode: "markers",
      x,
      y,
      customdata: objIds,
      text: objIds,
      hovertemplate:
        "<b>%{customdata}</b><br>" +
        `${xColumn}: %{x}<br>${yColumn}: %{y}<extra></extra>`,
      marker: {
        color: "#2a6f97",
        size: 8,
        opacity: 0.75,
      },
      error_x:
        xErrorIndex >= 0
          ? {
              type: "data",
              array: xErrors,
              visible: true,
            }
          : undefined,
      error_y:
        yErrorIndex >= 0
          ? {
              type: "data",
              array: yErrors,
              visible: true,
            }
          : undefined,
      name: "Sources",
    },
  ];

  if (colorColumn && colorIndex >= 0) {
    const colorValues = filteredRows.map((row) => row[colorIndex]);
    if (colorType === "number") {
      traces = [
        {
          ...traces[0],
          marker: {
            ...traces[0].marker,
            color: colorValues,
            colorscale: "Viridis",
            colorbar: { title: colorColumn },
          },
          hovertemplate:
            "<b>%{customdata}</b><br>" +
            `${xColumn}: %{x}<br>${yColumn}: %{y}<br>${colorColumn}: %{marker.color}<extra></extra>`,
        },
      ];
    } else if (colorType === "boolean") {
      traces = [true, false].map((booleanValue) => {
        const xs = [];
        const ys = [];
        const ids = [];
        const traceXErrors = [];
        const traceYErrors = [];
        colorValues.forEach((value, index) => {
          if (value === booleanValue) {
            xs.push(x[index]);
            ys.push(y[index]);
            ids.push(objIds[index]);
            if (xErrorIndex >= 0) {
              traceXErrors.push(xErrors[index]);
            }
            if (yErrorIndex >= 0) {
              traceYErrors.push(yErrors[index]);
            }
          }
        });

        return {
          type: "scattergl",
          mode: "markers",
          x: xs,
          y: ys,
          customdata: ids,
          text: ids,
          name: booleanValue ? "True" : "False",
          hovertemplate:
            "<b>%{customdata}</b><br>" +
            `${xColumn}: %{x}<br>${yColumn}: %{y}<br>${colorColumn}: ${
              booleanValue ? "True" : "False"
            }<extra></extra>`,
          marker: {
            color: BOOLEAN_COLORS[String(booleanValue)],
            size: 8,
            opacity: 0.82,
          },
          error_x:
            xErrorIndex >= 0
              ? {
                  type: "data",
                  array: traceXErrors,
                  visible: true,
                }
              : undefined,
          error_y:
            yErrorIndex >= 0
              ? {
                  type: "data",
                  array: traceYErrors,
                  visible: true,
                }
              : undefined,
        };
      });
    } else {
      const counts = new Map();
      colorValues.forEach((value) => {
        const label = value == null ? "NULL" : String(value);
        counts.set(label, (counts.get(label) || 0) + 1);
      });
      const sortedLabels = Array.from(counts.entries())
        .sort((left, right) => right[1] - left[1])
        .map(([label]) => label);
      const primaryLabels =
        sortedLabels.length > MAX_CATEGORICAL_COLOR_GROUPS
          ? sortedLabels.slice(0, MAX_CATEGORICAL_COLOR_GROUPS - 1)
          : sortedLabels;
      const groups = [...primaryLabels];
      if (sortedLabels.length > MAX_CATEGORICAL_COLOR_GROUPS) {
        groups.push("Other");
      }

      traces = groups.map((group, traceIndex) => {
        const xs = [];
        const ys = [];
        const ids = [];
        const traceXErrors = [];
        const traceYErrors = [];
        colorValues.forEach((value, index) => {
          const label = value == null ? "NULL" : String(value);
          const normalizedGroup =
            groups.includes(label) && label !== "Other" ? label : "Other";
          if (normalizedGroup === group) {
            xs.push(x[index]);
            ys.push(y[index]);
            ids.push(objIds[index]);
            if (xErrorIndex >= 0) {
              traceXErrors.push(xErrors[index]);
            }
            if (yErrorIndex >= 0) {
              traceYErrors.push(yErrors[index]);
            }
          }
        });
        return {
          type: "scattergl",
          mode: "markers",
          x: xs,
          y: ys,
          customdata: ids,
          text: ids,
          name: group,
          hovertemplate:
            "<b>%{customdata}</b><br>" +
            `${xColumn}: %{x}<br>${yColumn}: %{y}<br>${colorColumn}: ${group}<extra></extra>`,
          marker: {
            color: CATEGORICAL_COLORS[traceIndex],
            size: 8,
            opacity: 0.75,
          },
          error_x:
            xErrorIndex >= 0
              ? {
                  type: "data",
                  array: traceXErrors,
                  visible: true,
                }
              : undefined,
          error_y:
            yErrorIndex >= 0
              ? {
                  type: "data",
                  array: traceYErrors,
                  visible: true,
                }
              : undefined,
        };
      });
    }
  }

  const defaultXAxis =
    xColumn === "l" && !axisState?.xRange
      ? {
          title: { text: xColumn },
          automargin: true,
          type: logX ? "log" : "linear",
          range: [-10, 10],
        }
      : {
          title: { text: xColumn },
          automargin: true,
          type: logX ? "log" : "linear",
        };
  const defaultYAxis =
    yColumn === "b" && !axisState?.yRange
      ? {
          title: { text: yColumn },
          automargin: true,
          type: logY ? "log" : "linear",
          range: [-10, 10],
        }
      : {
          title: { text: yColumn },
          automargin: true,
          type: logY ? "log" : "linear",
        };

  if (axisState?.xRange) {
    defaultXAxis.range = axisState.xRange;
  }
  if (axisState?.yRange) {
    defaultYAxis.range = axisState.yRange;
  }

  return (
    <Plot
      data={traces}
      layout={{
        autosize: true,
        height: 520,
        paper_bgcolor: "transparent",
        plot_bgcolor: "transparent",
        margin: { l: 72, r: 20, t: 20, b: 72 },
        legend: { orientation: "h" },
        xaxis: defaultXAxis,
        yaxis: defaultYAxis,
      }}
      style={{ width: "100%" }}
      config={{ responsive: true, displaylogo: false }}
      onClick={(event) => {
        const objId = event?.points?.[0]?.customdata;
        if (objId) {
          window.open(`/source/${objId}`, "_blank", "noopener,noreferrer");
        }
      }}
      onRelayout={(layout) => {
        const nextAxisState = {};
        if (
          layout["xaxis.range[0]"] !== undefined &&
          layout["xaxis.range[1]"] !== undefined
        ) {
          nextAxisState.xRange = [
            layout["xaxis.range[0]"],
            layout["xaxis.range[1]"],
          ];
        }
        if (
          layout["yaxis.range[0]"] !== undefined &&
          layout["yaxis.range[1]"] !== undefined
        ) {
          nextAxisState.yRange = [
            layout["yaxis.range[0]"],
            layout["yaxis.range[1]"],
          ];
        }
        if (layout["xaxis.autorange"] || layout["yaxis.autorange"]) {
          if (layout["xaxis.autorange"]) {
            nextAxisState.xRange = null;
          }
          if (layout["yaxis.autorange"]) {
            nextAxisState.yRange = null;
          }
        }
        if (Object.keys(nextAxisState).length > 0) {
          onAxisStateChange(nextAxisState);
        }
      }}
    />
  );
}

export default React.memo(SourceExplorerPlot);

SourceExplorerPlot.propTypes = {
  columns: PropTypes.arrayOf(PropTypes.string).isRequired,
  data: PropTypes.arrayOf(
    PropTypes.arrayOf(
      PropTypes.oneOfType([PropTypes.number, PropTypes.string, PropTypes.bool]),
    ),
  ).isRequired,
  xColumn: PropTypes.string,
  yColumn: PropTypes.string,
  colorColumn: PropTypes.string,
  colorType: PropTypes.string,
  xErrorColumn: PropTypes.string,
  yErrorColumn: PropTypes.string,
  logX: PropTypes.bool,
  logY: PropTypes.bool,
  axisState: PropTypes.shape({
    xRange: PropTypes.arrayOf(PropTypes.number),
    yRange: PropTypes.arrayOf(PropTypes.number),
  }),
  onAxisStateChange: PropTypes.func,
};

SourceExplorerPlot.defaultProps = {
  xColumn: null,
  yColumn: null,
  colorColumn: null,
  colorType: null,
  xErrorColumn: null,
  yErrorColumn: null,
  logX: false,
  logY: false,
  axisState: null,
  onAxisStateChange: () => {},
};
