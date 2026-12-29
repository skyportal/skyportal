import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import { useState } from "react";
import { Link } from "react-router-dom";

import Box from "@mui/material/Box";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Paper from "@mui/material/Paper";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";

import { useGetProfileQuery } from "../../../ducks/profile";
import { useGetAnalysesQuery } from "../../../ducks/source";
import Button from "../../Button";
import EmptyText from "../../EmptyText";
import AnalysisForm from "../../analysis/AnalysisForm";

dayjs.extend(utc);

interface NotebookAnalysesPanelProps {
  objId: string;
  onLoadResults: (analysis: { id: number; serviceName: string }) => void;
}

const NotebookAnalysesPanel = ({
  objId,
  onLoadResults,
}: NotebookAnalysesPanelProps) => {
  const { data, isLoading } = useGetAnalysesQuery({ params: { objID: objId } });
  const permissions = useGetProfileQuery().data?.permissions ?? [];
  const [formOpen, setFormOpen] = useState(false);

  const canRun =
    permissions.includes("Run Analyses") ||
    permissions.includes("System admin");
  const analyses = [...((data as any[] | undefined) ?? [])].sort(
    (a, b) => b.id - a.id,
  );

  return (
    <Paper
      elevation={0}
      data-testid="notebook-analyses-panel"
      sx={(theme) => ({
        p: 2,
        mb: 1.5,
        borderRadius: 3,
        border: 1,
        borderColor: "divider",
        bgcolor:
          theme.palette.mode === "light" ? "common.white" : "background.paper",
      })}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 1,
          mb: 1,
        }}
      >
        <Typography
          variant="subtitle1"
          sx={{ minWidth: 0, overflowWrap: "anywhere" }}
        >
          Analyses of {objId}
        </Typography>
        {canRun && (
          <Button
            primary
            size="small"
            sx={{ flexShrink: 0 }}
            onClick={() => setFormOpen(true)}
          >
            Start analysis
          </Button>
        )}
      </Box>
      {isLoading && <Skeleton variant="rounded" height="3rem" />}
      {!isLoading && analyses.length === 0 && (
        <EmptyText>No analyses yet</EmptyText>
      )}
      <Box sx={{ maxHeight: "20rem", overflowY: "auto" }}>
        {analyses.map((analysis) => {
          const serviceName =
            analysis.analysis_service_name ??
            `Service ${analysis.analysis_service_id}`;
          return (
            <Box
              key={analysis.id}
              sx={{
                display: "flex",
                flexWrap: "wrap",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 1,
                py: 0.75,
                borderTop: 1,
                borderColor: "divider",
              }}
            >
              <Box sx={{ minWidth: 0 }}>
                <Link to={`/source/${objId}/analysis/${analysis.id}`}>
                  {serviceName}
                </Link>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ display: "block", fontVariantNumeric: "tabular-nums" }}
                >
                  {analysis.status.replaceAll("_", " ")},{" "}
                  {dayjs.utc(analysis.created_at).format("YYYY-MM-DD HH:mm")}{" "}
                  UTC
                </Typography>
              </Box>
              {analysis.status === "completed" && (
                <Button
                  secondary
                  size="small"
                  onClick={() =>
                    onLoadResults({ id: analysis.id, serviceName })
                  }
                  data-testid={`load-analysis-${analysis.id}`}
                >
                  Load results
                </Button>
              )}
            </Box>
          );
        })}
      </Box>
      <Dialog
        open={formOpen}
        onClose={() => setFormOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>Start an analysis of {objId}</DialogTitle>
        <DialogContent>
          <AnalysisForm obj_id={objId} onStarted={() => setFormOpen(false)} />
        </DialogContent>
      </Dialog>
    </Paper>
  );
};

export default NotebookAnalysesPanel;
