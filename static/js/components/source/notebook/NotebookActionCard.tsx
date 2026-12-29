import { useState } from "react";
import { Link } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { POST } from "../../../API";
import { skyportalApi } from "../../../api/skyportalApi";
import { useGetAnalysisServicesQuery } from "../../../ducks/analysis_services";
import { useGetGroupsQuery } from "../../../ducks/groups";
import { useStartAnalysisMutation } from "../../../ducks/source";
import { useAppDispatch } from "../../../types/hooks";
import Button from "../../Button";
import { cardNoteSx, cardSx, cardTitleSx } from "../../comment/chatStyles";
import type { ActionOutput } from "./pyodideRunner";

const UPLOAD_ANALYSIS = "skyportal/NOTEBOOK_UPLOAD_ANALYSIS";

const shown = (value: unknown) => {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return text.length > 200 ? `${text.slice(0, 200)}…` : text;
};

interface NotebookActionCardProps {
  objId: string;
  action: ActionOutput;
}

// A run or upload a cell asked for; nothing is sent until this button. What it
// says comes from the API and the request itself, not from the cell's wording.
const NotebookActionCard = ({ objId, action }: NotebookActionCardProps) => {
  const dispatch = useAppDispatch();
  const { data: services } = useGetAnalysisServicesQuery();
  const { data: groups } = useGetGroupsQuery();
  const [startAnalysis] = useStartAnalysisMutation();
  const [loading, setLoading] = useState(false);
  const [doneId, setDoneId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!services) return null;
  const service: any = (services as any[]).find(
    (one) => one.id === action.analysis_service_id,
  );
  if (!service || action.obj_id !== objId) {
    return (
      <Box sx={cardSx}>
        <Typography sx={cardNoteSx}>
          {service
            ? `This notebook can only start analyses of ${objId}.`
            : "That analysis service is not available to you."}
        </Typography>
      </Box>
    );
  }

  const upload = action.action === "upload_analysis";
  const { payload } = action;
  const details: Record<string, unknown> = upload
    ? (payload["analysis"]?.results?.data ?? {})
    : (payload["analysis_parameters"] ?? {});
  const plots = payload["analysis"]?.plots?.length ?? 0;
  const groupNames = ((payload["group_ids"] ?? []) as number[]).map(
    (id) =>
      groups?.userAccessible?.find((group: any) => group.id === id)?.name ??
      `group ${id}`,
  );

  const submit = async () => {
    setError(null);
    setLoading(true);
    try {
      if (upload) {
        const result: any = await dispatch(
          POST(
            `/api/obj/${objId}/analysis_upload/${service.id}`,
            UPLOAD_ANALYSIS,
            payload,
          ),
        );
        if (result.status !== "success") throw new Error(result.message);
        dispatch(
          skyportalApi.util.invalidateTags([{ type: "Source", id: objId }]),
        );
        setDoneId(result.data.id);
      } else {
        const result: any = await startAnalysis({
          id: objId,
          analysis_service_id: service.id,
          formData: payload,
        }).unwrap();
        setDoneId(result.id);
      }
    } catch (e: any) {
      setError(e?.data?.message ?? e?.message ?? "The request failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <Box sx={cardSx} data-testid={`notebook-action-${action.action}`}>
      <Box sx={{ minWidth: 0, overflowWrap: "anywhere" }}>
        <Typography sx={cardTitleSx}>
          {upload ? "Upload results to" : "Start"}{" "}
          {service.display_name || service.name} on {objId}
        </Typography>
        {Object.keys(details).length > 0 && (
          <Box component="ul" sx={{ ...cardNoteSx, m: 0, pl: "1.1rem" }}>
            {Object.entries(details).map(([key, value]) => (
              <li key={key}>
                {key}: {shown(value)}
              </li>
            ))}
          </Box>
        )}
        <Typography sx={cardNoteSx}>
          {plots > 0 && `With ${plots} plot${plots === 1 ? "" : "s"}. `}
          Shared with{" "}
          {groupNames.length ? groupNames.join(", ") : "all your groups"}.
        </Typography>
        {!upload && service.name?.toUpperCase().endsWith("_OSG") && (
          <Typography sx={cardNoteSx}>
            Queues a job on the OSPool: results take minutes to hours.
          </Typography>
        )}
      </Box>
      {error && (
        <Alert severity="error" sx={{ alignSelf: "stretch" }}>
          {error}
        </Alert>
      )}
      {doneId !== null ? (
        <Typography sx={cardNoteSx}>
          {upload ? "Uploaded" : "Started"} as{" "}
          <Link to={`/source/${objId}/analysis/${doneId}`}>
            analysis {doneId}
          </Link>
          .
        </Typography>
      ) : (
        <Button primary async size="small" loading={loading} onClick={submit}>
          {upload ? "Upload results" : "Start analysis"}
        </Button>
      )}
    </Box>
  );
};

export default NotebookActionCard;
