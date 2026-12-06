import { useRef, useState } from "react";
import { Link } from "react-router-dom";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import DownloadIcon from "@mui/icons-material/Download";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";

import StyledDataGridBase, {
  DataGridToolbar,
  FULL_PAGE_HEIGHT,
} from "../StyledDataGrid";
import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import PublicationReviewPanel from "./PublicationReviewPanel";
import { emptyCell } from "./SharingServiceSubmissionsPage";
import {
  useGetPublicationReportsQuery,
  useRunGcnPublicationReportMutation,
  useRunSourcePublicationReportMutation,
  type PublicationReportDraft,
  type PublicationReportItem,
  type PublicationReview,
  type PublicationReviewChannel,
  type PublicationReviewGate,
  type PublicationReviewMode,
} from "../../ducks/publicationReports";

const StyledDataGrid: any = StyledDataGridBase;
const PERIODS = [7, 30, 90, 365];

const CHANNEL_LABELS: Record<PublicationReviewChannel, string> = {
  valency: "Valency",
  astronote: "TNS AstroNote",
  gcn_circular: "GCN Circular",
};

const STATUS_COLOR: Record<
  PublicationReportItem["status"],
  "default" | "success" | "warning" | "error" | "primary"
> = {
  draft: "default",
  approved: "success",
  needs_revision: "warning",
  blocked: "error",
  published: "primary",
};

const VERDICT_COLOR: Record<
  PublicationReview["verdict"],
  "success" | "warning" | "error"
> = {
  approve: "success",
  revise: "warning",
  block: "error",
};

function buildGcnWebformUrl(draft: PublicationReportDraft): string {
  const parts = [draft.abstract, ...Object.values(draft.sections ?? {})]
    .map((s) => (s || "").trim())
    .filter(Boolean);
  const body = parts.join("\n\n").slice(0, 5500);
  const params = new URLSearchParams({
    subject: (draft.title || "").trim(),
    body,
  });
  return `https://gcn.nasa.gov/circulars/new?${params.toString()}`;
}

function downloadBase64Zip(base64Data: string, filename: string) {
  const binary = window.atob(base64Data);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  const blob = new Blob([bytes], { type: "application/zip" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

interface ToolbarProps {
  days: number;
  setDays: (days: number) => void;
  channel: PublicationReviewChannel | "";
  setChannel: (channel: PublicationReviewChannel | "") => void;
}

const PublicationReportsToolbar = ({
  days,
  setDays,
  channel,
  setChannel,
}: ToolbarProps) => (
  <DataGridToolbar title="Publication reports">
    <TextField
      select
      size="small"
      value={channel}
      onChange={(e) =>
        setChannel(e.target.value as PublicationReviewChannel | "")
      }
      sx={{ minWidth: 150 }}
    >
      <MenuItem value="">All channels</MenuItem>
      <MenuItem value="valency">Valency</MenuItem>
      <MenuItem value="astronote">TNS AstroNote</MenuItem>
      <MenuItem value="gcn_circular">GCN Circular</MenuItem>
    </TextField>
    <TextField
      select
      size="small"
      value={days}
      onChange={(e) => setDays(Number(e.target.value))}
      sx={{ minWidth: 140 }}
    >
      {PERIODS.map((period) => (
        <MenuItem key={period} value={period}>
          Last {period} days
        </MenuItem>
      ))}
    </TextField>
  </DataGridToolbar>
);

const PublicationReportsPage = () => {
  const [days, setDays] = useState(30);
  const [channel, setChannel] = useState<PublicationReviewChannel | "">("");

  const { data, isFetching, refetch } = useGetPublicationReportsQuery({
    days,
    channel,
  });
  const [runSourceAction, { isLoading: isSourceRunning }] =
    useRunSourcePublicationReportMutation();
  const [runGcnAction, { isLoading: isGcnRunning }] =
    useRunGcnPublicationReportMutation();
  const isRunning = isSourceRunning || isGcnRunning;

  // Active editor dialog state
  const [activeReport, setActiveReport] =
    useState<PublicationReportItem | null>(null);
  const [editedDraft, setEditedDraft] = useState<PublicationReportDraft | null>(
    null,
  );
  const [keywordsText, setKeywordsText] = useState("");
  const [activeReview, setActiveReview] = useState<PublicationReview | null>(
    null,
  );
  const [activeGate, setActiveGate] = useState<PublicationReviewGate | null>(
    null,
  );
  const [reviewMode, setReviewMode] =
    useState<PublicationReviewMode>("advisory");
  const [includeCuratedRefs, setIncludeCuratedRefs] = useState(true);
  const [overrideReview, setOverrideReview] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [confirmPublishOpen, setConfirmPublishOpen] = useState(false);
  const activeReportIdRef = useRef<string | null>(null);

  const openEditor = (item: PublicationReportItem) => {
    activeReportIdRef.current = item.id;
    setActiveReport(item);
    setEditedDraft(item.draft ? { ...item.draft } : null);
    setKeywordsText((item.draft?.keywords ?? []).join(", "));
    setActiveReview(item.review ?? null);
    setActiveGate(item.review_gate ?? null);
    setReviewMode(item.review_gate?.mode ?? "advisory");
    setOverrideReview(false);
    setOverrideReason("");
    setFeedback(null);
  };

  const closeEditor = () => {
    activeReportIdRef.current = null;
    setActiveReport(null);
    setEditedDraft(null);
    setFeedback(null);
  };

  const buildDraftOverride = () => {
    if (!editedDraft) return undefined;
    return {
      title: editedDraft.title,
      abstract: editedDraft.abstract,
      sections: editedDraft.sections,
      keywords: keywordsText
        .split(",")
        .map((k) => k.trim())
        .filter(Boolean),
      version_notes: editedDraft.version_notes,
      draft_mode: "edited" as const,
      assistant_model: editedDraft.assistant_model,
      machine_contribution: editedDraft.machine_contribution,
    };
  };

  const runEditorAction = async (
    action: "draft" | "review" | "export" | "publish",
    options: { autoRevise?: boolean } = {},
  ) => {
    if (!activeReport) return;
    const reportId = activeReport.id;
    setFeedback(null);
    const commonPayload: {
      action: "draft" | "review" | "export" | "publish";
      include_curated_references: boolean;
      review_mode: PublicationReviewMode;
      run_agentic_review: boolean;
      auto_revise: boolean;
      override_review: boolean;
      override_reason?: string;
      target_work_id?: string;
      draft_override?: NonNullable<ReturnType<typeof buildDraftOverride>>;
    } = {
      action,
      include_curated_references: includeCuratedRefs,
      review_mode: reviewMode,
      run_agentic_review: action === "review" || Boolean(options.autoRevise),
      auto_revise: Boolean(options.autoRevise),
      override_review: overrideReview,
    };
    if (overrideReason.trim()) {
      commonPayload.override_reason = overrideReason.trim();
    }
    if (activeReport.work_id) {
      commonPayload.target_work_id = activeReport.work_id;
    }
    const overrideObj = action === "draft" ? undefined : buildDraftOverride();
    if (overrideObj) {
      commonPayload.draft_override = overrideObj;
    }

    try {
      const resp =
        activeReport.scope === "gcn_event"
          ? await runGcnAction({
              dateobs: activeReport.resource_id,
              payload: commonPayload,
            }).unwrap()
          : await runSourceAction({
              sourceId: activeReport.resource_id,
              payload: {
                ...commonPayload,
                review_channel: activeReport.channel,
              },
            }).unwrap();

      if (activeReportIdRef.current !== reportId) return;
      setEditedDraft(resp.draft);
      setKeywordsText((resp.draft.keywords ?? []).join(", "));
      setActiveReview(resp.review ?? null);
      setActiveGate(resp.review_gate ?? null);

      if (action === "export" && resp.bundle_base64) {
        downloadBase64Zip(resp.bundle_base64, resp.filename);
        setFeedback(`Exported ${resp.filename}.`);
      } else if (action === "review") {
        setFeedback(
          options.autoRevise
            ? `Auto-revision finished (${resp.review?.verdict ?? "reviewed"}).`
            : `Review completed: ${resp.review?.verdict ?? "done"}.`,
        );
      } else if (
        action === "publish" &&
        resp.publish_result?.status === "ready_for_terminal" &&
        resp.bundle_base64
      ) {
        downloadBase64Zip(resp.bundle_base64, resp.filename);
        setFeedback(
          `Downloaded ${resp.filename}. Submit it with: ${resp.publish_result.cli_command}`,
        );
      } else if (action === "publish") {
        setFeedback(
          resp.publish_result?.review_url
            ? `Published: ${resp.publish_result.review_url}`
            : `Submission status: ${resp.publish_result?.status ?? "completed"}.`,
        );
      } else {
        setFeedback("Regenerated draft from latest SkyPortal facts.");
      }
      refetch();
    } catch (err: any) {
      if (activeReportIdRef.current !== reportId) return;
      const msg =
        err?.data?.message || err?.message || `Failed to run ${action}.`;
      if (err?.data?.data?.review) {
        setActiveReview(err.data.data.review);
      }
      if (err?.data?.data?.review_gate) {
        setActiveGate(err.data.data.review_gate);
      }
      setFeedback(msg);
    }
  };

  const reports = data?.reports ?? [];

  const columns = [
    {
      field: "resource_id",
      headerName: "Target",
      flex: 0.9,
      minWidth: 145,
      renderCell: (params: any) => {
        const row: PublicationReportItem = params.row;
        const href =
          row.scope === "gcn_event"
            ? `/gcn_events/${encodeURIComponent(row.resource_id)}`
            : `/source/${row.resource_id}`;
        return (
          <Link to={href} style={{ fontWeight: 500 }}>
            {row.resource_id}
          </Link>
        );
      },
    },
    {
      field: "channel",
      headerName: "Channel",
      flex: 0.7,
      minWidth: 130,
      renderCell: (params: any) => {
        const ch = params.value as PublicationReviewChannel;
        return (
          <Chip
            size="small"
            variant="outlined"
            label={CHANNEL_LABELS[ch] ?? ch}
          />
        );
      },
    },
    {
      field: "title",
      headerName: "Title",
      flex: 1.8,
      minWidth: 220,
      renderCell: (params: any) => (
        <Typography variant="body2" sx={{ fontWeight: 500 }}>
          {params.value || "Untitled"}
        </Typography>
      ),
    },
    {
      field: "status",
      headerName: "Status",
      flex: 0.7,
      minWidth: 130,
      renderCell: (params: any) => {
        const row: PublicationReportItem = params.row;
        return (
          <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
            <Chip
              size="small"
              color={STATUS_COLOR[row.status] ?? "default"}
              label={row.status.replace(/_/g, " ")}
            />
            {row.url && (
              <a
                href={row.url}
                target="_blank"
                rel="noopener noreferrer"
                title="Open published work"
              >
                <OpenInNewIcon fontSize="small" />
              </a>
            )}
          </Stack>
        );
      },
    },
    {
      field: "review",
      headerName: "Referee Review",
      flex: 1.0,
      minWidth: 180,
      sortable: false,
      renderCell: (params: any) => {
        const rev: PublicationReview | null | undefined = params.row.review;
        if (!rev) return emptyCell;
        const nBlock = rev.counts?.blocker ?? 0;
        const nMajor = rev.counts?.major ?? 0;
        const suffix =
          nBlock > 0
            ? ` (${nBlock} blocker)`
            : nMajor > 0
              ? ` (${nMajor} major)`
              : "";
        return (
          <Chip
            size="small"
            color={VERDICT_COLOR[rev.verdict] ?? "default"}
            label={`${rev.verdict}${suffix}`}
          />
        );
      },
    },
    {
      field: "updated_by",
      headerName: "Author",
      flex: 0.6,
      minWidth: 100,
      renderCell: (params: any) => params.value || emptyCell,
    },
    {
      field: "updated_at",
      headerName: "Updated (UTC)",
      flex: 0.85,
      minWidth: 155,
      renderCell: (params: any) =>
        params.value
          ? String(params.value).replace("T", " ").slice(0, 19)
          : emptyCell,
    },
    {
      field: "actions",
      headerName: "Actions",
      flex: 0.8,
      minWidth: 135,
      sortable: false,
      filterable: false,
      renderCell: (params: any) => (
        <Button
          secondary
          size="small"
          onClick={() => openEditor(params.row as PublicationReportItem)}
        >
          Edit / Review
        </Button>
      ),
    },
  ];

  return (
    <Box>
      <StyledDataGrid
        height={FULL_PAGE_HEIGHT}
        loading={isFetching}
        rows={reports}
        columns={columns}
        getRowId={(row: PublicationReportItem) => row.id}
        getRowHeight={() => "auto"}
        sx={{
          "& .MuiDataGrid-cell": {
            whiteSpace: "normal",
            alignItems: "center",
            py: 1,
          },
        }}
        slots={{ toolbar: PublicationReportsToolbar }}
        slotProps={{ toolbar: { days, setDays, channel, setChannel } }}
        showToolbar
      />

      <Dialog
        open={Boolean(activeReport)}
        onClose={closeEditor}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          {activeReport
            ? `${CHANNEL_LABELS[activeReport.channel] ?? activeReport.channel} Report — ${activeReport.resource_id}`
            : "Edit / Review Report"}
        </DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            {feedback && <Alert severity="info">{feedback}</Alert>}

            <Stack
              direction={{ xs: "column", sm: "row" }}
              spacing={2}
              sx={{ alignItems: "center" }}
            >
              <FormControl size="small" sx={{ minWidth: 170 }}>
                <InputLabel id="pub-report-review-mode">Review Gate</InputLabel>
                <Select
                  labelId="pub-report-review-mode"
                  label="Review Gate"
                  value={reviewMode}
                  onChange={(e) =>
                    setReviewMode(e.target.value as PublicationReviewMode)
                  }
                >
                  <MenuItem value="advisory">Advisory (warn only)</MenuItem>
                  <MenuItem value="gate">Strict Gate (block blockers)</MenuItem>
                  <MenuItem value="off">Off</MenuItem>
                </Select>
              </FormControl>

              <FormControlLabel
                control={
                  <Checkbox
                    size="small"
                    checked={includeCuratedRefs}
                    onChange={(e) => setIncludeCuratedRefs(e.target.checked)}
                  />
                }
                label="Attach curated citations & summaries"
              />
            </Stack>

            <PublicationReviewPanel
              review={activeReview}
              reviewGate={activeGate}
              reviewMode={reviewMode}
              isRunning={isRunning}
              onRunReview={() => runEditorAction("review")}
              onAutoRevise={() =>
                runEditorAction("review", { autoRevise: true })
              }
              overrideReview={overrideReview}
              onOverrideReviewChange={setOverrideReview}
              overrideReason={overrideReason}
              onOverrideReasonChange={setOverrideReason}
            />

            {editedDraft ? (
              <>
                <TextField
                  label="Title"
                  size="small"
                  fullWidth
                  value={editedDraft.title}
                  onChange={(e) =>
                    setEditedDraft({ ...editedDraft, title: e.target.value })
                  }
                />
                <TextField
                  label="Abstract / Summary"
                  size="small"
                  fullWidth
                  multiline
                  minRows={3}
                  value={editedDraft.abstract}
                  onChange={(e) =>
                    setEditedDraft({ ...editedDraft, abstract: e.target.value })
                  }
                />
                {Object.entries(editedDraft.sections ?? {}).map(
                  ([secKey, secVal]) => (
                    <TextField
                      key={secKey}
                      label={secKey.replace(/_/g, " ")}
                      size="small"
                      fullWidth
                      multiline
                      minRows={2}
                      value={secVal}
                      onChange={(e) =>
                        setEditedDraft({
                          ...editedDraft,
                          sections: {
                            ...editedDraft.sections,
                            [secKey]: e.target.value,
                          },
                        })
                      }
                    />
                  ),
                )}
                <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                  <TextField
                    label="Keywords (comma-separated)"
                    size="small"
                    fullWidth
                    value={keywordsText}
                    onChange={(e) => setKeywordsText(e.target.value)}
                  />
                  <TextField
                    label="Version notes"
                    size="small"
                    fullWidth
                    value={editedDraft.version_notes ?? ""}
                    onChange={(e) =>
                      setEditedDraft({
                        ...editedDraft,
                        version_notes: e.target.value,
                      })
                    }
                  />
                </Stack>
              </>
            ) : (
              <Alert severity="info">
                No editable draft text is cached for this published entry yet.
                Click &ldquo;Regenerate Draft&rdquo; to load a fresh draft from
                current SkyPortal data.
              </Alert>
            )}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, py: 1.5, gap: 1, flexWrap: "wrap" }}>
          <Button
            secondary
            size="small"
            disabled={isRunning}
            onClick={() => runEditorAction("draft")}
          >
            Regenerate Draft
          </Button>
          <Button
            secondary
            size="small"
            disabled={isRunning || !editedDraft}
            endIcon={<DownloadIcon />}
            onClick={() => runEditorAction("export")}
          >
            Export ZIP
          </Button>
          {editedDraft && (
            <Button
              secondary
              size="small"
              component="a"
              href={buildGcnWebformUrl(editedDraft)}
              target="_blank"
              rel="noopener noreferrer"
              endIcon={<OpenInNewIcon />}
            >
              Open in GCN Web Form
            </Button>
          )}
          {editedDraft && activeReport?.scope === "source" && (
            <Button
              secondary
              size="small"
              component="a"
              href="https://www.wis-tns.org/astronotes/add"
              target="_blank"
              rel="noopener noreferrer"
              endIcon={<OpenInNewIcon />}
            >
              Open TNS AstroNote Form
            </Button>
          )}
          {activeReport?.channel === "valency" && (
            <Button
              primary
              size="small"
              disabled={isRunning || !editedDraft}
              onClick={() => setConfirmPublishOpen(true)}
            >
              {isRunning ? (
                <CircularProgress size={16} color="inherit" />
              ) : (
                "Publish"
              )}
            </Button>
          )}
          <Button secondary size="small" onClick={closeEditor}>
            Close
          </Button>
        </DialogActions>
      </Dialog>
      <ConfirmDeletionDialog
        dialogOpen={confirmPublishOpen}
        closeDialog={() => setConfirmPublishOpen(false)}
        deleteFunction={() => {
          setConfirmPublishOpen(false);
          runEditorAction("publish");
        }}
        resourceName="report"
        title="Publish to Valency Hub?"
        message="The edited report is submitted to Valency Hub."
      />
    </Box>
  );
};

export default PublicationReportsPage;
