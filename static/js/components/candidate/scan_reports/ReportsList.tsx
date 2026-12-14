import { useState } from "react";
import { useNavigate } from "react-router-dom";
import Typography from "@mui/material/Typography";
import { styled } from "@mui/material/styles";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Pagination from "@mui/material/Pagination";
import ExpandLess from "@mui/icons-material/ExpandLess";
import ExpandMore from "@mui/icons-material/ExpandMore";
import AddIcon from "@mui/icons-material/Add";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import { useGetScanReportsQuery } from "../../../ducks/candidate/scan_reports";
import { useIsReadOnly } from "../../../ducks/profile";
import ReportItems from "./ReportItems";
import GenerateReportForm from "./GenerateReportForm";
import DownloadReport from "./DownloadReport";

const List = styled("div")({
  display: "flex",
  flexDirection: "column",
});

const Fields = styled("div")({
  display: "flex",
  textAlign: "center",
});

const FieldsAndItems = styled("div")({
  borderBottom: "1px solid #d3d3d3",
  paddingBottom: "0.8rem",
  marginBottom: "0.8rem",
});

const FieldsTitle = styled(Fields)({
  paddingBottom: "0.8rem",
  marginBottom: "0.8rem",
  fontWeight: "bold",
  borderBottom: "1px solid grey",
});

const Field = styled("div")({
  display: "flex",
  alignItems: "center",
  padding: "0.1rem 0.5rem",
  minWidth: "200px",
  flex: 1,
});

const FieldTitle = styled(Field)({
  borderColor: "grey",
});

const Item = styled("div")({
  display: "flex",
  textAlign: "center",
  paddingBottom: "0.8rem",
  marginBottom: "0.8rem",
});

const NUM_PER_PAGE = 25;

const ReportsList = () => {
  const navigate = useNavigate();
  const isReadOnly = useIsReadOnly();
  const [page, setPage] = useState(1);
  const { data: scanReports, isFetching: loading } = useGetScanReportsQuery({
    numPerPage: NUM_PER_PAGE,
    page,
  });
  const reports = scanReports?.reports ?? [];
  const totalMatches = scanReports?.totalMatches ?? 0;
  const [idReportOpen, setIdReportOpen] = useState<any>(null);
  const [generateReportDialogOpen, setGenerateReportDialogOpen] =
    useState(false);

  const displayDate = (date: any) => {
    return new Date(date).toLocaleDateString("en-US", {
      hour: "2-digit",
      month: "2-digit",
      day: "2-digit",
      year: "numeric",
    });
  };

  return (
    <Box>
      <Typography variant="h5" sx={{ marginBottom: "1rem" }}>
        <b>Candidate scanning report</b>
      </Typography>
      <Paper sx={{ padding: "1rem", overflowX: "scroll" }}>
        <List>
          <FieldsTitle>
            <FieldTitle>Date</FieldTitle>
            <FieldTitle>Author</FieldTitle>
            <FieldTitle>Groups</FieldTitle>
            <FieldTitle sx={{ justifyContent: "right" }}>
              {!isReadOnly && (
                <>
                  <IconButton
                    name="new_report"
                    onClick={() => setGenerateReportDialogOpen(true)}
                  >
                    <Tooltip title="Generate a report of scanned candidates">
                      <AddIcon />
                    </Tooltip>
                  </IconButton>
                  <GenerateReportForm
                    dialogOpen={generateReportDialogOpen}
                    setDialogOpen={setGenerateReportDialogOpen}
                  />
                </>
              )}
            </FieldTitle>
          </FieldsTitle>
          {reports.length > 0 ? (
            reports.map((scanReport: any) => (
              <FieldsAndItems key={scanReport.id}>
                <Fields>
                  <Field>{displayDate(scanReport.created_at)}</Field>
                  <Field>{scanReport.author}</Field>
                  <Field
                    sx={{
                      display: "flex",
                      flexDirection: "column",
                      alignItems: "flex-start",
                      gap: 0.5,
                    }}
                  >
                    {scanReport.groups.map((group: any) => (
                      <Chip
                        label={group.name}
                        title={group.name}
                        key={group.id}
                        size="small"
                        onClick={() => navigate(`/group/${group.id}`)}
                      />
                    ))}
                  </Field>
                  <Field sx={{ justifyContent: "right" }}>
                    <IconButton
                      onClick={() =>
                        setIdReportOpen(
                          idReportOpen === scanReport.id ? null : scanReport.id,
                        )
                      }
                    >
                      {idReportOpen === scanReport.id ? (
                        <ExpandLess />
                      ) : (
                        <ExpandMore />
                      )}
                    </IconButton>
                    <DownloadReport report={scanReport} />
                  </Field>
                </Fields>
                {idReportOpen === scanReport.id && (
                  <ReportItems
                    reportId={scanReport.id}
                    isMultiGroup={scanReport.groups.length > 1}
                  />
                )}
              </FieldsAndItems>
            ))
          ) : (
            <Item
              sx={{
                display: "flex",
                justifyContent: "center",
                paddingTop: "1rem",
              }}
            >
              {loading ? (
                <CircularProgress size={24} />
              ) : (
                <Box sx={{ color: "text.secondary" }}>
                  No scanning reports found.
                </Box>
              )}
            </Item>
          )}
        </List>
        {totalMatches > NUM_PER_PAGE && (
          <Box
            sx={{
              display: "flex",
              justifyContent: "center",
              marginTop: "1rem",
            }}
          >
            <Pagination
              count={Math.ceil(totalMatches / NUM_PER_PAGE)}
              page={page}
              onChange={(_event, value) => setPage(value)}
            />
          </Box>
        )}
      </Paper>
    </Box>
  );
};

export default ReportsList;
