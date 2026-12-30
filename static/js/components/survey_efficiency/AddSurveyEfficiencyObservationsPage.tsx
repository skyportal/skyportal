import { useState } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { alpha, lighten } from "@mui/material/styles";
import CloseIcon from "@mui/icons-material/Close";
import { skipToken } from "@reduxjs/toolkit/query";

import Button from "../Button";
import SurveyEfficiencyForm from "./SurveyEfficiencyForm";
import SurveyEfficiencyObservationsLists from "./SurveyEfficiencyObservationsLists";
import { useSurveySimService } from "./surveyEfficiencyConfig";

import {
  useGetGcnEventQuery,
  useGetGcnEventSurveyEfficiencyQuery,
} from "../../ducks/gcnEvent";

interface AddSurveyEfficiencyObservationsPageProps {
  dateobs: string;
}

const AddSurveyEfficiencyObservationsPage = ({
  dateobs,
}: AddSurveyEfficiencyObservationsPageProps) => {
  const [dialogOpen, setDialogOpen] = useState(false);
  const { surveySimService, hasSurveySim } = useSurveySimService();

  const { data: gcnEvent } = useGetGcnEventQuery(dateobs ?? skipToken);
  const { data: surveyEfficiency } = useGetGcnEventSurveyEfficiencyQuery(
    gcnEvent?.id != null ? { gcnID: gcnEvent["id"] } : skipToken,
  );

  const openDialog = () => {
    setDialogOpen(true);
  };

  const closeDialog = () => {
    setDialogOpen(false);
  };

  const surveyEfficiencyAnalysisList = surveyEfficiency || [];

  return (
    <>
      <Button
        secondary
        size="small"
        onClick={openDialog}
        data-testid={`addSimSurveyButton_${gcnEvent?.id}`}
      >
        Survey Efficiency
      </Button>
      <Dialog
        open={dialogOpen}
        onClose={closeDialog}
        fullWidth
        maxWidth="lg"
        slotProps={{
          paper: {
            sx: {
              borderRadius: 3,
              bgcolor: (theme) =>
                theme.palette.mode === "light"
                  ? "common.white"
                  : "background.paper",
            },
          },
        }}
      >
        <DialogTitle
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1.5,
            py: 1.75,
          }}
        >
          <Stack
            direction="row"
            spacing={1.25}
            sx={{ alignItems: "center", flexWrap: "wrap" }}
          >
            <Typography variant="h6" component="span" sx={{ fontWeight: 600 }}>
              Survey Efficiency
            </Typography>
            <Chip
              size="small"
              label={
                hasSurveySim
                  ? `survey-sim (${surveySimService?.name})`
                  : "Legacy SimSurvey"
              }
              sx={(theme) => ({
                height: 22,
                fontSize: "0.72rem",
                fontWeight: 600,
                bgcolor: hasSurveySim
                  ? alpha(theme.palette.primary.main, 0.12)
                  : alpha(theme.palette.text.primary, 0.08),
                color: hasSurveySim
                  ? theme.palette.mode === "dark"
                    ? lighten(theme.palette.primary.main, 0.45)
                    : theme.palette.primary.dark
                  : theme.palette.text.secondary,
              })}
            />
          </Stack>
          <IconButton
            size="small"
            aria-label="Close"
            onClick={closeDialog}
            sx={{ color: "text.secondary" }}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </DialogTitle>
        <DialogContent dividers sx={{ py: 2.5 }}>
          <Stack spacing={2.5}>
            <Box
              sx={{
                p: 2,
                borderRadius: 2.5,
                border: 1,
                borderColor: "divider",
                bgcolor: (theme) =>
                  theme.palette.mode === "light"
                    ? "common.white"
                    : alpha(theme.palette.background.default, 0.35),
              }}
            >
              <SurveyEfficiencyForm gcnevent={gcnEvent as any} />
            </Box>
            <SurveyEfficiencyObservationsLists
              survey_efficiency_analyses={surveyEfficiencyAnalysisList || []}
              dateobs={dateobs}
            />
          </Stack>
        </DialogContent>
      </Dialog>
    </>
  );
};

export default AddSurveyEfficiencyObservationsPage;
