import { useMemo, useState } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import CollapsibleDataGrid from "../CollapsibleDataGrid";
import { TableProgressText } from "../ProgressIndicators";
import { useDeleteSurveyEfficiencyObservationPlanMutation } from "../../ducks/survey_efficiency_observation_plans";
import { buildSurveyEfficiencyColumns } from "./SurveyEfficiencyColumns";

interface SurveyEfficiencyObservationPlanListsProps {
  survey_efficiency_analyses: any[];
  dateobs?: string | undefined;
}

const SurveyEfficiencyObservationPlanLists = ({
  survey_efficiency_analyses,
  dateobs,
}: SurveyEfficiencyObservationPlanListsProps) => {
  const dispatch = useAppDispatch();
  const [deleteSurveyEfficiencyObservationPlan] =
    useDeleteSurveyEfficiencyObservationPlanMutation();
  const [isDeleting, setIsDeleting] = useState<number | string | null>(null);

  const sortedRows = useMemo(
    () =>
      [...(survey_efficiency_analyses || [])].sort(
        (a: any, b: any) =>
          new Date(b.created_at || 0).getTime() -
          new Date(a.created_at || 0).getTime(),
      ),
    [survey_efficiency_analyses],
  );

  const handleDelete = async (id: number | string) => {
    setIsDeleting(id);
    try {
      await deleteSurveyEfficiencyObservationPlan(id).unwrap();
      dispatch(showNotification("Survey efficiency successfully deleted."));
    } catch {
      // Error notification is handled by the base query.
    }
    setIsDeleting(null);
  };

  if (sortedRows.length === 0) {
    return (
      <Typography variant="body2" color="text.secondary" sx={{ px: 0.5 }}>
        No survey efficiency analyses have been run for this observation plan
        yet.
      </Typography>
    );
  }

  const runningCount = sortedRows.filter(
    (a: any) => a.status === "running",
  ).length;

  const columns = buildSurveyEfficiencyColumns({
    dateobs,
    plotUrlForRow: (row) => `/api/observation_plan/${row.id}/simsurvey/plot`,
    isDeleting,
    onDelete: handleDelete,
  });

  return (
    <Box>
      <CollapsibleDataGrid
        title="Survey Efficiency Results"
        defaultOpen
        rows={sortedRows}
        columns={columns}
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
          children: <TableProgressText nbItems={runningCount} />,
        }}
      />
    </Box>
  );
};

export default SurveyEfficiencyObservationPlanLists;
