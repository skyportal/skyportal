import { useState } from "react";
import Stack from "@mui/material/Stack";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import DownloadIcon from "@mui/icons-material/Download";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import CollapsibleDataGrid from "../CollapsibleDataGrid";

import { TableProgressText } from "../ProgressIndicators";
import { useDeleteSurveyEfficiencyObservationsMutation } from "../../ducks/survey_efficiency_observations";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { download } from "../../utils/download";

interface SurveyEfficiencyObservationsListsProps {
  survey_efficiency_analyses: any[];
}

const SurveyEfficiencyObservationsLists = ({
  survey_efficiency_analyses,
}: SurveyEfficiencyObservationsListsProps) => {
  const dispatch = useAppDispatch();

  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const [isDeleting, setIsDeleting] = useState<any>(null);
  const [deleteSurveyEfficiencyObservations] =
    useDeleteSurveyEfficiencyObservationsMutation();

  if (!survey_efficiency_analyses || survey_efficiency_analyses.length === 0) {
    return <p>No survey efficiency analyses for this event...</p>;
  }

  const handleDelete = async (id: any) => {
    setIsDeleting(id);
    try {
      await deleteSurveyEfficiencyObservations(id).unwrap();
      dispatch(showNotification("Survey efficiency successfully deleted."));
    } catch {
      // Error notification is handled by the base query.
    }
    setIsDeleting(null);
  };

  const instLookUp = instrumentList.reduce((r: any, a: any) => {
    r[a.id] = a;
    return r;
  }, {});

  const analysesGroupedByInstId = survey_efficiency_analyses.reduce(
    (r: any, a: any) => {
      r[a.instrument_id] = [...(r[a.instrument_id] || []), a];
      return r;
    },
    {},
  );

  Object.values(analysesGroupedByInstId).forEach((value: any) => {
    value.sort();
  });

  Object.keys(analysesGroupedByInstId).forEach((key) => {
    analysesGroupedByInstId[key].sort(
      (a: any, b: any) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );
  });

  const columns: any[] = [
    { field: "status", headerName: "Status", flex: 1, minWidth: 120 },
    {
      field: "payload",
      headerName: "Payload",
      flex: 2,
      minWidth: 200,
      maxWidth: 640,
      sortable: false,
      // valueGetter keeps the payload searchable via the toolbar quick filter.
      valueGetter: (_value: any, row: any) => JSON.stringify(row.payload || {}),
      renderCell: (params: any) => (
        <p
          style={{
            maxHeight: "120px",
            overflowWrap: "break-word",
            overflowY: "auto",
          }}
        >
          {JSON.stringify(params.row.payload || {})}
        </p>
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
      width: 90,
      sortable: false,
      renderCell: (params: any) => (
        <div>
          <Button
            primary
            href={`/api/observation/simsurvey/${params.row.id}/plot`}
            size="small"
            type="submit"
            data-testid={`simsurvey_${params.row.id}`}
          >
            Plot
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
                  secondary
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

  const handleDownload = () => {
    const allKeys = survey_efficiency_analyses.reduce((r: any, a: any) => {
      Object.keys(a.payload).forEach((key) => {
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
    ];

    const data = survey_efficiency_analyses.map((analysis: any) =>
      columnsDownload.map((key) => {
        if (key === "id") return analysis.id;
        if (key === "status") return analysis[key];
        if (key === "ntransients")
          return analysis.number_of_transients || "N/A";
        if (key === "ncovered") return analysis.number_in_covered || "N/A";
        if (key === "ndetected") return analysis.number_detected || "N/A";
        if (key === "efficiency") return analysis.efficiency || "N/A";
        return typeof analysis.payload[key] === "object"
          ? JSON.stringify(analysis.payload[key])
          : analysis.payload[key];
      }),
    );

    const head = `${columnsDownload.join(",")}\n`;
    const body = data.map((row: any) => row.join(","));
    const result = head + body.join("\n");
    download(result, "text/csv;charset=utf-8;", "observations.csv");
  };

  const runningCount = (survey_efficiency_analyses || []).filter(
    (a: any) => a.status === "running",
  ).length;

  return (
    <Stack spacing={1}>
      {Object.keys(analysesGroupedByInstId).map((instrument_id) => (
        <CollapsibleDataGrid
          key={instrument_id}
          title={`${instLookUp[instrument_id].name} Requests`}
          defaultOpen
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
                    <DownloadIcon />
                  </IconButton>
                </Tooltip>
              </>
            ),
          }}
          rows={analysesGroupedByInstId[instrument_id]}
          columns={columns}
        />
      ))}
    </Stack>
  );
};

export default SurveyEfficiencyObservationsLists;
