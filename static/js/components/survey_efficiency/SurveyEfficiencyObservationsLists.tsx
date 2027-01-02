import { useMemo, useState } from "react";
import Stack from "@mui/material/Stack";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import DownloadIcon from "@mui/icons-material/Download";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import CollapsibleDataGrid from "../CollapsibleDataGrid";

import { TableProgressText } from "../ProgressIndicators";
import { useDeleteSurveyEfficiencyObservationsMutation } from "../../ducks/survey_efficiency_observations";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { download } from "../../utils/download";
import { buildSurveyEfficiencyColumns } from "./SurveyEfficiencyColumns";
import { parseSurveySimSummary } from "./surveyEfficiencyConfig";

interface SurveyEfficiencyObservationsListsProps {
  survey_efficiency_analyses: any[];
  dateobs?: string | undefined;
}

const SurveyEfficiencyObservationsLists = ({
  survey_efficiency_analyses,
  dateobs,
}: SurveyEfficiencyObservationsListsProps) => {
  const dispatch = useAppDispatch();

  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const [isDeleting, setIsDeleting] = useState<number | string | null>(null);
  const [deleteSurveyEfficiencyObservations] =
    useDeleteSurveyEfficiencyObservationsMutation();

  const instLookUp = useMemo(() => {
    const map: Record<string, any> = {};
    instrumentList.forEach((inst: any) => {
      map[inst.id] = inst;
    });
    return map;
  }, [instrumentList]);

  const analysesGroupedByInstId = useMemo(() => {
    const grouped: Record<string, any[]> = {};
    (survey_efficiency_analyses || []).forEach((a: any) => {
      const key = String(a.instrument_id);
      const list = grouped[key] ?? [];
      list.push(a);
      grouped[key] = list;
    });
    Object.values(grouped).forEach((list) => {
      list.sort(
        (a: any, b: any) =>
          new Date(b.created_at || 0).getTime() -
          new Date(a.created_at || 0).getTime(),
      );
    });
    return grouped;
  }, [survey_efficiency_analyses]);

  if (!survey_efficiency_analyses || survey_efficiency_analyses.length === 0) {
    return (
      <Typography variant="body2" color="text.secondary" sx={{ px: 0.5 }}>
        No survey efficiency analyses have been run for executed observations on
        this event yet.
      </Typography>
    );
  }

  const handleDelete = async (id: number | string) => {
    setIsDeleting(id);
    try {
      await deleteSurveyEfficiencyObservations(id).unwrap();
      dispatch(showNotification("Survey efficiency successfully deleted."));
    } catch {
      // Error notification is handled by the base query.
    }
    setIsDeleting(null);
  };

  const columns = buildSurveyEfficiencyColumns({
    dateobs,
    plotUrlForRow: (row) => `/api/observation/simsurvey/${row.id}/plot`,
    isDeleting,
    onDelete: handleDelete,
    showObservationWindow: true,
  });

  const handleDownload = () => {
    const allKeys = survey_efficiency_analyses.reduce((r: string[], a: any) => {
      Object.keys(a.payload || {}).forEach((key) => {
        if (!r.includes(key)) {
          r.push(key);
        }
      });
      return r;
    }, []);

    const columnsDownload = [
      "id",
      ...allKeys,
      "status",
      "ntransients",
      "ncovered",
      "ndetected",
      "efficiency",
      "prob_2d",
      "prob_3d",
      "area_deg2",
    ];

    const escapeCsv = (val: unknown): string => {
      const str = val == null ? "N/A" : String(val);
      return /[",\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
    };

    const data = survey_efficiency_analyses.map((analysis: any) => {
      const summary = parseSurveySimSummary(analysis);
      return columnsDownload.map((key) => {
        if (key === "id") return escapeCsv(analysis.id);
        if (key === "status") return escapeCsv(analysis.status);
        if (key === "ntransients")
          return escapeCsv(analysis.number_of_transients);
        if (key === "ncovered") return escapeCsv(analysis.number_in_covered);
        if (key === "ndetected") return escapeCsv(analysis.number_detected);
        if (key === "efficiency") return escapeCsv(analysis.efficiency);
        if (key === "prob_2d") return escapeCsv(summary?.prob_2d);
        if (key === "prob_3d") return escapeCsv(summary?.prob_3d);
        if (key === "area_deg2") return escapeCsv(summary?.area_deg2);
        const val = analysis.payload?.[key];
        return escapeCsv(typeof val === "object" ? JSON.stringify(val) : val);
      });
    });

    const head = `${columnsDownload.join(",")}\n`;
    const body = data.map((row: string[]) => row.join(","));
    const result = head + body.join("\n");
    download(result, "text/csv;charset=utf-8;", "observations.csv");
  };

  return (
    <Stack spacing={1.5}>
      {Object.entries(analysesGroupedByInstId).map(([instrument_id, rows]) => {
        const runningCount = rows.filter(
          (a: any) => a.status === "running",
        ).length;
        const instName =
          instLookUp[instrument_id]?.name ??
          rows[0]?.payload?.instrument_name ??
          `Instrument #${instrument_id}`;
        return (
          <CollapsibleDataGrid
            key={instrument_id}
            title={`${instName} Efficiency Results`}
            defaultOpen
            getRowHeight={() => "auto"}
            sx={{
              "& .MuiDataGrid-cell": {
                py: 1,
                display: "flex",
                alignItems: "center",
              },
            }}
            toolbar={{
              showExport: false,
              showColumns: false,
              showQuickFilter: false,
              children: (
                <>
                  <TableProgressText nbItems={runningCount} />
                  <Tooltip title="Download CSV">
                    <IconButton
                      size="small"
                      aria-label="Download CSV"
                      data-testid="download-survey-efficiency-button"
                      onClick={handleDownload}
                    >
                      <DownloadIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                </>
              ),
            }}
            rows={rows}
            columns={columns}
          />
        );
      })}
    </Stack>
  );
};

export default SurveyEfficiencyObservationsLists;
