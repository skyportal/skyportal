import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha, lighten } from "@mui/material/styles";
import DeleteIcon from "@mui/icons-material/Delete";
import DownloadIcon from "@mui/icons-material/Download";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import { Link } from "react-router-dom";

import {
  formatModelLabel,
  formatOptionalParams,
  formatPayloadSummary,
  formatPercent,
  getStatusChipProps,
  getSurveySimAnalysisId,
  isSurveySimRow,
  parseSurveySimSummary,
} from "./surveyEfficiencyConfig";

interface BuildColumnsOptions {
  dateobs?: string | undefined;
  plotUrlForRow: (row: any) => string;
  isDeleting: number | string | null;
  onDelete: (id: number | string) => void;
  showObservationWindow?: boolean | undefined;
}

export const buildSurveyEfficiencyColumns = ({
  dateobs,
  plotUrlForRow,
  isDeleting,
  onDelete,
  showObservationWindow = false,
}: BuildColumnsOptions): any[] => [
  {
    field: "status",
    headerName: "Status",
    width: 115,
    renderCell: (params: any) => {
      const { label, color, fullText } = getStatusChipProps(params.row.status);
      const chip = (
        <Chip
          size="small"
          label={label}
          sx={(theme) => {
            const paletteColor =
              color === "default" ? null : theme.palette[color];
            return {
              height: 22,
              fontSize: "0.72rem",
              fontWeight: 600,
              bgcolor: paletteColor
                ? alpha(paletteColor.main, 0.14)
                : alpha(theme.palette.text.primary, 0.08),
              color: paletteColor
                ? theme.palette.mode === "dark"
                  ? paletteColor.light
                  : paletteColor.dark
                : theme.palette.text.secondary,
            };
          }}
        />
      );
      return fullText !== label ? (
        <Tooltip title={fullText}>{chip}</Tooltip>
      ) : (
        chip
      );
    },
  },
  {
    field: "payload",
    headerName: "Model & Parameters",
    flex: 2.2,
    minWidth: 250,
    sortable: false,
    valueGetter: (_value: any, row: any) => JSON.stringify(row.payload || {}),
    renderCell: (params: any) => {
      const row = params.row;
      const payload = row.payload || {};
      const modelName = payload.model_name ?? payload.modelName;
      const modelLabel = formatModelLabel(modelName);
      const optLabel = formatOptionalParams(
        modelName,
        payload.optional_injection_parameters ??
          payload.optionalInjectionParameters,
      );
      const summaryLine = formatPayloadSummary(payload);
      const surveySim = isSurveySimRow(row);

      const windowLine =
        showObservationWindow && payload.start_date && payload.end_date
          ? `${String(payload.start_date).slice(0, 16).replace("T", " ")} → ${String(payload.end_date).slice(0, 16).replace("T", " ")} UTC`
          : null;

      return (
        <Tooltip
          title={
            <Box
              component="pre"
              sx={{
                m: 0,
                fontSize: "0.72rem",
                maxWidth: 420,
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
              }}
            >
              {JSON.stringify(payload, null, 2)}
            </Box>
          }
          placement="top-start"
          enterDelay={400}
        >
          <Box sx={{ minWidth: 0, py: 0.25 }}>
            <Stack
              direction="row"
              spacing={0.75}
              sx={{ alignItems: "center", flexWrap: "wrap" }}
            >
              <Typography variant="body2" sx={{ fontWeight: 600 }}>
                {modelLabel}
              </Typography>
              {optLabel && (
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ fontVariantNumeric: "tabular-nums" }}
                >
                  ({optLabel})
                </Typography>
              )}
              {surveySim && (
                <Typography
                  variant="caption"
                  sx={(theme) => ({
                    px: 0.6,
                    py: 0.1,
                    borderRadius: 1,
                    fontSize: "0.68rem",
                    fontWeight: 600,
                    bgcolor: alpha(theme.palette.primary.main, 0.1),
                    color:
                      theme.palette.mode === "dark"
                        ? lighten(theme.palette.primary.main, 0.45)
                        : theme.palette.primary.dark,
                  })}
                >
                  survey-sim
                </Typography>
              )}
            </Stack>
            {summaryLine && (
              <Typography
                variant="caption"
                color="text.secondary"
                component="div"
                sx={{ fontVariantNumeric: "tabular-nums", lineHeight: 1.4 }}
              >
                {summaryLine}
              </Typography>
            )}
            {windowLine && (
              <Typography
                variant="caption"
                color="text.secondary"
                component="div"
                sx={{ fontVariantNumeric: "tabular-nums", lineHeight: 1.35 }}
              >
                {windowLine}
              </Typography>
            )}
          </Box>
        </Tooltip>
      );
    },
  },
  {
    field: "coverage",
    headerName: "Sky Coverage",
    flex: 1.1,
    minWidth: 155,
    sortable: false,
    renderCell: (params: any) => {
      const row = params.row;
      const summary = parseSurveySimSummary(row);
      if (summary && (summary.prob_2d != null || summary.prob_3d != null)) {
        return (
          <Box sx={{ fontVariantNumeric: "tabular-nums" }}>
            <Typography variant="body2" sx={{ fontWeight: 500 }}>
              {summary.prob_2d != null &&
                `2D ${formatPercent(summary.prob_2d)}`}
              {summary.prob_2d != null && summary.prob_3d != null && " · "}
              {summary.prob_3d != null &&
                `3D ${formatPercent(summary.prob_3d)}`}
            </Typography>
            {summary.area_deg2 != null && (
              <Typography variant="caption" color="text.secondary">
                {`${Number(summary.area_deg2).toFixed(1)} deg²`}
                {summary.n_observations != null &&
                  ` · ${summary.n_observations} obs`}
              </Typography>
            )}
          </Box>
        );
      }

      if (row.number_in_covered != null && row.number_of_transients) {
        const frac = row.number_in_covered / row.number_of_transients;
        return (
          <Box sx={{ fontVariantNumeric: "tabular-nums" }}>
            <Typography variant="body2" sx={{ fontWeight: 500 }}>
              {formatPercent(frac)}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              {`${Number(row.number_in_covered).toLocaleString()} / ${Number(row.number_of_transients).toLocaleString()}`}
            </Typography>
          </Box>
        );
      }

      return (
        <Typography variant="body2" color="text.secondary">
          —
        </Typography>
      );
    },
  },
  {
    field: "efficiency",
    headerName: "Efficiency",
    flex: 1,
    minWidth: 140,
    sortable: false,
    renderCell: (params: any) => {
      const row = params.row;
      if (row.efficiency == null) {
        return (
          <Typography variant="body2" color="text.secondary">
            —
          </Typography>
        );
      }
      return (
        <Box sx={{ fontVariantNumeric: "tabular-nums" }}>
          <Typography variant="body2" sx={{ fontWeight: 700 }}>
            {formatPercent(row.efficiency)}
          </Typography>
          {row.number_detected != null && row.number_of_transients != null && (
            <Typography variant="caption" color="text.secondary">
              {`${Number(row.number_detected).toLocaleString()} / ${Number(row.number_of_transients).toLocaleString()} det`}
            </Typography>
          )}
        </Box>
      );
    },
  },
  {
    field: "actions",
    headerName: "Actions",
    width: 155,
    sortable: false,
    filterable: false,
    renderCell: (params: any) => {
      const row = params.row;
      const analysisId = getSurveySimAnalysisId(row);
      const surveySim = isSurveySimRow(row);
      const isComplete =
        String(row.status || "").toLowerCase() === "complete" ||
        String(row.status || "").toLowerCase() === "completed";

      return (
        <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
          {surveySim && analysisId != null && dateobs && (
            <Tooltip title={`Open survey-sim analysis #${analysisId}`}>
              <Chip
                component={Link}
                to={`/gcn_events/${dateobs}/analysis/${analysisId}`}
                clickable
                size="small"
                variant="outlined"
                label={`#${analysisId}`}
                icon={<OpenInNewIcon sx={{ fontSize: "0.85rem !important" }} />}
                sx={{ height: 24, fontSize: "0.74rem", fontWeight: 500 }}
              />
            </Tooltip>
          )}
          {!surveySim && isComplete && (
            <Tooltip title="Download SimSurvey summary plot">
              <IconButton
                size="small"
                href={plotUrlForRow(row)}
                aria-label="Download plot"
                data-testid={`simsurvey_${row.id}`}
              >
                <DownloadIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          )}
          {isDeleting === row.id ? (
            <CircularProgress size={18} />
          ) : (
            <Tooltip title="Delete analysis">
              <IconButton
                size="small"
                color="error"
                aria-label="Delete survey efficiency analysis"
                onClick={() => onDelete(row.id)}
                data-testid={`deleteRequest_${row.id}`}
              >
                <DeleteIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          )}
        </Stack>
      );
    },
  },
];
