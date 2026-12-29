import { useState } from "react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import CollapsibleDataGrid from "../CollapsibleDataGrid";

import { useDeleteSurveyEfficiencyObservationPlanMutation } from "../../ducks/survey_efficiency_observation_plans";

interface SurveyEfficiencyObservationPlanListsProps {
  survey_efficiency_analyses: any[];
}

const SurveyEfficiencyObservationPlanLists = ({
  survey_efficiency_analyses,
}: SurveyEfficiencyObservationPlanListsProps) => {
  const dispatch = useAppDispatch();
  const [deleteSurveyEfficiencyObservationPlan] =
    useDeleteSurveyEfficiencyObservationPlanMutation();
  const [isDeleting, setIsDeleting] = useState<any>(null);

  if (!survey_efficiency_analyses || survey_efficiency_analyses.length === 0) {
    return <p>No survey efficiency analyses for this observation plan...</p>;
  }

  const handleDelete = async (id: any) => {
    setIsDeleting(id);
    try {
      await deleteSurveyEfficiencyObservationPlan(id).unwrap();
      dispatch(showNotification("Survey efficiency successfully deleted."));
    } catch {
      // Error notification is handled by the base query.
    }
    setIsDeleting(null);
  };

  const columns: any[] = [
    { field: "status", headerName: "Status", flex: 1, minWidth: 120 },
    {
      field: "payload",
      headerName: "Payload",
      flex: 1,
      minWidth: 160,
      sortable: false,
      renderCell: (params: any) => (
        <div>{JSON.stringify(params.row.payload)}</div>
      ),
    },
    {
      field: "ntransients",
      headerName: "Number of Transients",
      flex: 1,
      minWidth: 160,
      sortable: false,
      renderCell: (params: any) => (
        <div>
          {params.row.number_of_transients != null ? (
            <div>{params.row.number_of_transients}</div>
          ) : (
            <div>N/A</div>
          )}
        </div>
      ),
    },
    {
      field: "ncovered",
      headerName: "Number in Covered Region",
      flex: 1,
      minWidth: 180,
      sortable: false,
      renderCell: (params: any) => (
        <div>
          {params.row.number_in_covered != null ? (
            <div>{params.row.number_in_covered}</div>
          ) : (
            <div>N/A</div>
          )}
        </div>
      ),
    },
    {
      field: "ndetected",
      headerName: "Number Detected",
      flex: 1,
      minWidth: 150,
      sortable: false,
      renderCell: (params: any) => (
        <div>
          {params.row.number_detected != null ? (
            <div>{params.row.number_detected}</div>
          ) : (
            <div>N/A</div>
          )}
        </div>
      ),
    },
    {
      field: "efficiency",
      headerName: "Efficiency",
      flex: 1,
      minWidth: 110,
      sortable: false,
      renderCell: (params: any) => (
        <div>
          {params.row.efficiency != null ? (
            <div>{params.row.efficiency.toFixed(3)}</div>
          ) : (
            <div>N/A</div>
          )}
        </div>
      ),
    },
    {
      field: "plot",
      headerName: " ",
      width: 140,
      sortable: false,
      renderCell: (params: any) => (
        <div>
          <Button
            primary
            href={`/api/observation_plan/${params.row.id}/simsurvey/plot`}
            size="small"
            type="submit"
            data-testid={`simsurvey_${params.row.id}`}
          >
            Download Plot
          </Button>
        </div>
      ),
    },
    {
      field: "delete",
      headerName: " ",
      width: 100,
      sortable: false,
      filterable: false,
      renderCell: (params: any) => {
        const analysis = params.row;
        return (
          <div>
            {isDeleting === analysis.id ? (
              <div>
                <CircularProgress />
              </div>
            ) : (
              <div>
                <Button
                  primary
                  onClick={() => {
                    handleDelete(analysis.id);
                  }}
                  size="small"
                  type="submit"
                  data-testid={`deleteRequest_${analysis.id}`}
                >
                  Delete
                </Button>
              </div>
            )}
          </div>
        );
      },
    },
  ];

  return (
    <Box sx={{ my: 2 }}>
      <CollapsibleDataGrid
        title="Survey Analysis Requests"
        rows={survey_efficiency_analyses}
        columns={columns}
      />
    </Box>
  );
};

export default SurveyEfficiencyObservationPlanLists;
