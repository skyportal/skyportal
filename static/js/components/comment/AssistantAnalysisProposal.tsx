import { skipToken } from "@reduxjs/toolkit/query";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import { useState } from "react";
import { Link } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";

import { useCommentPanel } from "../../contexts/CommentPanelContext";
import { useGetAnalysisServicesQuery } from "../../ducks/analysis_services";
import { AssistantAnalysisRun } from "../../ducks/assistant";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  useGetAnalysesQuery,
  useGetAssociatedGcnsQuery,
  useStartAnalysisMutation,
} from "../../ducks/source";
import { utc_to_mjd } from "../../units";
import { formParameters } from "../analysis/analysisSchema";
import { cardNoteSx, cardSx, cardTitleSx, pillButtonSx } from "./chatStyles";

dayjs.extend(utc);

const shown = (value: unknown) =>
  typeof value === "string" ? value : JSON.stringify(value);

interface AssistantAnalysisProposalProps {
  run: AssistantAnalysisRun;
  offeredAt: string;
}

// A run the assistant checked and offered; nothing starts until this button.
// It posts what the source page's Analyses form would for the same choices.
const AssistantAnalysisProposal = ({
  run,
  offeredAt,
}: AssistantAnalysisProposalProps) => {
  const { target } = useCommentPanel();
  const onPage = target?.type === "source" && String(target.id) === run.obj_id;
  const { data: services } = useGetAnalysisServicesQuery();
  const { data: groups } = useGetGroupsQuery();
  // A run of this service since the offer means the button was already pressed.
  const { data: since } = useGetAnalysesQuery(
    onPage
      ? {
          params: {
            objID: run.obj_id,
            analysisServiceID: run.analysis_service_id,
            startDate: offeredAt,
          },
        }
      : skipToken,
  );
  const [startAnalysis, { isLoading }] = useStartAnalysisMutation();
  const [startedId, setStartedId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const service: any = (services as any[] | undefined)?.find(
    (s) => s.id === run.analysis_service_id,
  );
  const options = service?.optional_analysis_parameters ?? {};
  const needsTriggerTime =
    "trigger_time" in options &&
    run.analysis_parameters?.["trigger_time"] === undefined;
  const { data: associatedGcns, isLoading: gcnsLoading } =
    useGetAssociatedGcnsQuery(
      onPage && needsTriggerTime ? run.obj_id : skipToken,
    );
  if (!services) return null;

  const label = service?.display_name || service?.name;
  const gcn = needsTriggerTime ? associatedGcns?.gcns?.[0] : undefined;
  const triggerTime = utc_to_mjd(gcn);
  const chosen = Object.entries(run.analysis_parameters ?? {}).map(
    ([key, value]) => [key, shown(value)] as const,
  );
  if (triggerTime !== null) {
    chosen.push(["trigger_time", `${triggerTime.toFixed(5)}, from GCN ${gcn}`]);
  }
  const groupNames = (run.group_ids ?? []).map(
    (id) =>
      groups?.userAccessible?.find((g: any) => g.id === id)?.name ??
      `group ${id}`,
  );
  const earlier = ((since as any[] | undefined) ?? []).find(
    (a) =>
      a.obj_id === run.obj_id &&
      !dayjs.utc(a.created_at).isBefore(dayjs.utc(offeredAt)),
  );
  const startedAs = startedId ?? earlier?.id ?? null;

  const handleStart = async () => {
    setError(null);
    try {
      const result: any = await startAnalysis({
        id: run.obj_id,
        analysis_service_id: run.analysis_service_id,
        formData: {
          analysis_parameters: formParameters(service, {
            ...run.analysis_parameters,
            ...(triggerTime !== null && { trigger_time: triggerTime }),
          }),
          show_plots: run.show_plots,
          show_parameters: run.show_parameters,
          show_corner: run.show_corner,
          ...(run.group_ids?.length ? { group_ids: run.group_ids } : {}),
        },
      }).unwrap();
      setStartedId(result?.id ?? -1);
    } catch (e: any) {
      setError(e?.data?.message ?? "Could not start this analysis.");
    }
  };

  if (!service) {
    return (
      <Box sx={cardSx}>
        <Typography sx={cardTitleSx}>Proposed analysis</Typography>
        <Typography sx={cardNoteSx}>
          Analysis service {run.analysis_service_id} is not available to you.
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={cardSx}>
      <Box>
        <Typography sx={cardTitleSx}>
          Proposed analysis: {label} on {run.obj_id}
        </Typography>
        {chosen.length > 0 && (
          <Box component="ul" sx={{ ...cardNoteSx, m: 0, pl: "1.1rem" }}>
            {chosen.map(([key, value]) => (
              <li key={key}>
                {options[key]?.title ?? key}: {value}
              </li>
            ))}
          </Box>
        )}
        <Typography sx={cardNoteSx}>
          {chosen.length ? "Everything else" : "Every setting"} at the
          service&apos;s defaults. Shared with{" "}
          {groupNames.length ? groupNames.join(", ") : "all your groups"}.
        </Typography>
        {service.name?.toUpperCase().endsWith("_OSG") && (
          <Typography sx={cardNoteSx}>
            Queues a job on the OSPool: results take minutes to hours and appear
            under Analyses on the source page.
          </Typography>
        )}
      </Box>
      {error && (
        <Alert
          severity="error"
          sx={{ alignSelf: "stretch", fontSize: "0.75rem" }}
        >
          {error}
        </Alert>
      )}
      {startedAs !== null ? (
        <Typography sx={cardNoteSx}>
          Started
          {startedAs > 0 ? ` as analysis ${startedAs}` : ""}. Follow it under
          Analyses on the source page.
        </Typography>
      ) : onPage ? (
        <Button
          size="small"
          variant="contained"
          disableElevation
          onClick={handleStart}
          disabled={isLoading || gcnsLoading}
          sx={pillButtonSx}
        >
          Start analysis
        </Button>
      ) : (
        <Typography sx={cardNoteSx}>
          Open <Link to={`/source/${run.obj_id}`}>{run.obj_id}</Link> to start
          it.
        </Typography>
      )}
    </Box>
  );
};

export default AssistantAnalysisProposal;
