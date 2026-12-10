import { useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import InputLabel from "@mui/material/InputLabel";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ContentCopyIcon from "@mui/icons-material/ContentCopy";
import DownloadIcon from "@mui/icons-material/Download";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";

import { useGetProfileQuery } from "../../../ducks/profile";
import {
  useGetValencyStatusQuery,
  useRecordValencyWorkMutation,
  useRunValencyAnalysisMutation,
  type PublicationReviewChannel,
  type PublicationReviewMode,
  type ValencyActionPayload,
  type ValencyDraft,
  type ValencyDraftResponse,
  type ValencyRecordPayload,
} from "../../../ducks/valency";
import Button from "../../Button";
import PublicationReviewPanel from "../../sharing_service/PublicationReviewPanel";

interface ValencyPublishProps {
  sourceId: string;
  sourceGroups?: Array<{ id: number; name: string }>;
}

const SECTION_FIELDS: Array<{
  key: keyof ValencyDraft["sections"];
  label: string;
}> = [
  { key: "discovery_and_observations", label: "Discovery & Observations" },
  { key: "photometry_and_spectroscopy", label: "Photometry & Spectroscopy" },
  { key: "interpretation", label: "Host Environment & Interpretation" },
  { key: "followup_recommendations", label: "Follow-up Recommendations" },
];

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

const ValencyPublish = ({
  sourceId,
  sourceGroups = [],
}: ValencyPublishProps) => {
  const { data: currentUser } = useGetProfileQuery();
  const manageSourcesAccess = Boolean(
    currentUser?.permissions?.includes("Manage sources"),
  );

  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState(0);

  const { data: statusData } = useGetValencyStatusQuery(sourceId, {
    skip: !open,
  });
  const [runValencyAnalysis, { isLoading: isRunning }] =
    useRunValencyAnalysisMutation();
  const [recordValencyWork, { isLoading: isRecording }] =
    useRecordValencyWorkMutation();

  // Scope & drafting options
  const [includePhotometry, setIncludePhotometry] = useState(true);
  const [includeSpectroscopy, setIncludeSpectroscopy] = useState(true);
  const [includeClassifications, setIncludeClassifications] = useState(true);
  const [includeSummary, setIncludeSummary] = useState(true);
  const [includeGcnEvents, setIncludeGcnEvents] = useState(true);
  const [includeAnalyses, setIncludeAnalyses] = useState(true);
  const [includeAnalysisPlots, setIncludeAnalysisPlots] = useState(true);
  const [includeAgentComments, setIncludeAgentComments] = useState(true);
  const [includeLiterature, setIncludeLiterature] = useState(true);
  const [includeCuratedRefs, setIncludeCuratedRefs] = useState(true);
  const [reviewChannel, setReviewChannel] =
    useState<PublicationReviewChannel>("astronote");
  const [astronoteArchetype, setAstronoteArchetype] = useState<
    "auto" | "fast_transient" | "classification" | "followup"
  >("auto");
  const [sourceGroup, setSourceGroup] = useState("");
  const [fetchLiveTnsAstronotes, setFetchLiveTnsAstronotes] = useState(false);
  const [reviewMode, setReviewMode] =
    useState<PublicationReviewMode>("advisory");
  const [overrideReview, setOverrideReview] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [analogQuery, setAnalogQuery] = useState("");
  const [includeLightcurvePlot, setIncludeLightcurvePlot] = useState(true);
  const [includeColorPanel, setIncludeColorPanel] = useState(true);
  const [includeCutoutPlot, setIncludeCutoutPlot] = useState(true);
  const [includePhaseSpacePlot, setIncludePhaseSpacePlot] = useState(true);
  const [triggerServiceIds, setTriggerServiceIds] = useState<number[]>([]);
  const [includeNonPublicGroups, setIncludeNonPublicGroups] = useState(false);
  const [useAssistant, setUseAssistant] = useState(true);
  const [license, setLicense] = useState<"CC-BY-4.0" | "CC-BY-SA-4.0">(
    "CC-BY-4.0",
  );
  const [primaryField, setPrimaryField] = useState("physics-and-astronomy");
  const [authorNotes, setAuthorNotes] = useState("");
  const [acknowledgments, setAcknowledgments] = useState("");

  // Editable draft state
  const [result, setResult] = useState<ValencyDraftResponse | null>(null);
  const [editedDraft, setEditedDraft] = useState<ValencyDraft | null>(null);
  const [keywordsText, setKeywordsText] = useState("");
  const [previewKind, setPreviewKind] = useState<
    "none" | "tex" | "toml" | "atel"
  >("none");
  const [atelRef, setAtelRef] = useState("");

  // Direct Valency Hub CLI v1 submission state
  const [hubToken, setHubToken] = useState("");
  const [targetWorkId, setTargetWorkId] = useState("");
  const [targetInitialized, setTargetInitialized] = useState(false);
  const [integrityNote, setIntegrityNote] = useState("");

  // Record published Valency permalink
  const [workRef, setWorkRef] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);

  const uuidRe =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const updatableWorks = (statusData?.publications ?? []).filter((pub) =>
    uuidRe.test(pub.work_id),
  );

  useEffect(() => {
    if (!targetInitialized && updatableWorks.length > 0 && !targetWorkId) {
      const latest = updatableWorks[0];
      if (latest) {
        setTargetWorkId(latest.work_id);
      }
      setTargetInitialized(true);
    }
  }, [targetInitialized, updatableWorks, targetWorkId]);

  const publicGroupName = statusData?.public_group_name ?? "Sitewide Group";
  const allGroupIds = sourceGroups.map((g) => g.id);
  const scopedGroupIds = includeNonPublicGroups ? allGroupIds : [];
  const canSubmitViaApi =
    Boolean(statusData?.direct_publish_enabled) || Boolean(hubToken.trim());

  const buildBasePayload = (
    action:
      | "draft"
      | "review"
      | "export"
      | "dry_run"
      | "publish"
      | "record_atel"
      | "resolve_integrity",
    includeEditedDraft: boolean,
    options: { runAgenticReview?: boolean; autoRevise?: boolean } = {},
  ): ValencyActionPayload => {
    const payload: ValencyActionPayload = {
      action,
      group_ids: scopedGroupIds,
      include_photometry: includePhotometry,
      include_spectroscopy: includeSpectroscopy,
      include_classifications: includeClassifications,
      include_summary: includeSummary,
      include_gcn_events: includeGcnEvents,
      include_analyses: includeAnalyses,
      include_analysis_plots: includeAnalysisPlots,
      include_agent_comments: includeAgentComments,
      include_literature: includeLiterature,
      include_curated_references: includeCuratedRefs,
      review_channel: reviewChannel,
      review_mode: reviewMode,
      run_agentic_review: Boolean(
        options.runAgenticReview || action === "review",
      ),
      auto_revise: Boolean(options.autoRevise),
      override_review: overrideReview,
      include_lightcurve_plot: includeLightcurvePlot,
      include_color_panel: includeColorPanel,
      include_cutout_plot: includeCutoutPlot,
      include_phase_space_plot: includePhaseSpacePlot,
      use_assistant: useAssistant,
      license,
      primary_field: primaryField.trim() || "physics-and-astronomy",
    };
    if (overrideReason.trim()) {
      payload.override_reason = overrideReason.trim();
    }
    if (includeLiterature && analogQuery.trim()) {
      payload.analog_query = analogQuery.trim();
    }
    if (reviewChannel === "astronote") {
      payload.astronote_archetype = astronoteArchetype;
      if (sourceGroup.trim()) {
        payload.source_group = sourceGroup.trim();
      }
      if (fetchLiveTnsAstronotes) {
        payload.fetch_live_tns_astronotes = true;
      }
    }
    if (action === "draft" && triggerServiceIds.length > 0) {
      payload.trigger_service_ids = triggerServiceIds;
    }
    if (authorNotes.trim()) {
      payload.author_notes = authorNotes.trim();
    }
    if (acknowledgments.trim()) {
      payload.acknowledgments = acknowledgments.trim();
    }
    if (targetWorkId.trim()) {
      payload.target_work_id = targetWorkId.trim();
    }
    if (
      hubToken.trim() &&
      (action === "dry_run" ||
        action === "publish" ||
        action === "resolve_integrity")
    ) {
      payload.hub_token = hubToken.trim();
    }
    if (includeEditedDraft && editedDraft) {
      payload.draft_override = {
        title: editedDraft.title,
        abstract: editedDraft.abstract,
        sections: { ...editedDraft.sections },
        keywords: keywordsText
          .split(",")
          .map((k) => k.trim())
          .filter(Boolean),
        version_notes: editedDraft.version_notes,
        draft_mode: editedDraft.draft_mode,
        assistant_model: editedDraft.assistant_model,
        machine_contribution: editedDraft.machine_contribution,
      };
    }
    return payload;
  };

  const handleGenerateDraft = async () => {
    setFeedback(null);
    try {
      const res = await runValencyAnalysis({
        sourceId,
        payload: buildBasePayload("draft", false),
      }).unwrap();
      setResult(res);
      setTriggerServiceIds([]);
      setEditedDraft(res.draft);
      setKeywordsText(res.draft.keywords.join(", "));
      setTab(1);
    } catch {
      // skyportalBaseQuery dispatches the error notification
    }
  };

  const handleRunReview = async (autoRevise = false) => {
    setFeedback(null);
    try {
      const res = await runValencyAnalysis({
        sourceId,
        payload: buildBasePayload("review", true, {
          runAgenticReview: true,
          autoRevise,
        }),
      }).unwrap();
      setResult(res);
      setEditedDraft(res.draft);
      setKeywordsText(res.draft.keywords.join(", "));
      setFeedback(
        autoRevise
          ? `Auto-revision complete (verdict: ${res.review?.verdict ?? "done"}).`
          : `Referee review complete (verdict: ${res.review?.verdict ?? "done"}).`,
      );
    } catch {
      // notification handled centrally
    }
  };

  const handleExportZip = async () => {
    setFeedback(null);
    try {
      const res = await runValencyAnalysis({
        sourceId,
        payload: buildBasePayload("export", true),
      }).unwrap();
      setResult(res);
      if (res.bundle_base64) {
        downloadBase64Zip(res.bundle_base64, res.filename);
        setFeedback(
          `Downloaded ${res.filename} (${(res.size_bytes / 1024).toFixed(1)} KB) with valency.toml and main.tex.`,
        );
      }
    } catch {
      // notification handled centrally
    }
  };

  const handleDryRun = async () => {
    setFeedback(null);
    try {
      const res = await runValencyAnalysis({
        sourceId,
        payload: buildBasePayload("dry_run", true),
      }).unwrap();
      setResult(res);
      setFeedback(
        res.publish_result?.message ??
          "Validated against Valency Hub (/api/cli/v1/check).",
      );
    } catch {
      // notification handled centrally
    }
  };

  const handleDirectSubmitDraft = async () => {
    setFeedback(null);
    try {
      const res = await runValencyAnalysis({
        sourceId,
        payload: buildBasePayload("publish", true),
      }).unwrap();
      setResult(res);
      const pubStatus = res.publish_result?.status;
      if (pubStatus === "finalized") {
        setHubToken("");
        if (res.publish_result?.work_id) {
          setTargetWorkId(res.publish_result.work_id);
        }
      }
      if (
        pubStatus === "names_not_set" ||
        pubStatus === "integrity_response_required" ||
        pubStatus === "unchanged" ||
        pubStatus === "open_submission_exists"
      ) {
        setFeedback(
          res.publish_result?.message ??
            "Additional action is required before finalizing on Valency Hub.",
        );
      } else if (res.publish_result?.review_url) {
        setFeedback(
          res.publish_result.message ??
            "Draft finalized on Valency Hub. Open the review link below to inspect checks and publish.",
        );
      } else if (res.publish_result?.message) {
        setFeedback(res.publish_result.message);
      }
    } catch (err: any) {
      const gated = err?.data?.data;
      if (gated?.review || gated?.review_gate) {
        setResult(
          (prev) =>
            prev && {
              ...prev,
              review: gated.review ?? prev.review,
              review_gate: gated.review_gate ?? prev.review_gate,
            },
        );
        setTab(1);
      }
    }
  };

  const handleResolveIntegrity = async (
    answer: "new_version" | "different_work",
  ) => {
    const pub = result?.publish_result;
    if (!pub?.submission_id || !pub.finding_id) return;
    setFeedback(null);
    try {
      const payload = buildBasePayload("resolve_integrity", true);
      payload.submission_id = pub.submission_id;
      payload.finding_id = pub.finding_id;
      payload.integrity_answer = answer;
      if (answer === "different_work" && integrityNote.trim()) {
        payload.integrity_note = integrityNote.trim();
      }
      const res = await runValencyAnalysis({
        sourceId,
        payload,
      }).unwrap();
      setResult(res);
      setIntegrityNote("");
      if (res.publish_result?.status === "finalized") {
        setHubToken("");
        if (res.publish_result.work_id) {
          setTargetWorkId(res.publish_result.work_id);
        }
      }
      setFeedback(
        res.publish_result?.message ??
          "Resolved duplicate check and finalized draft on Valency Hub.",
      );
    } catch {
      // notification handled centrally
    }
  };

  const handleRecordLink = async () => {
    if (!workRef.trim()) return;
    setFeedback(null);
    try {
      const payload: ValencyRecordPayload = {
        work_ref: workRef.trim(),
        license,
        group_ids: allGroupIds,
        post_comment: true,
      };
      if (editedDraft?.title) {
        payload.title = editedDraft.title;
      }
      if (editedDraft?.draft_mode) {
        payload.draft_mode = editedDraft.draft_mode;
      }
      if (editedDraft?.assistant_model !== undefined) {
        payload.assistant_model = editedDraft.assistant_model;
      }
      const recorded = await recordValencyWork({
        sourceId,
        payload,
      }).unwrap();
      setWorkRef("");
      setFeedback(`Recorded Valency Hub work ${recorded.permalink_id}.`);
    } catch {
      // notification handled centrally
    }
  };

  const handleRecordAtel = async () => {
    if (!atelRef.trim()) return;
    setFeedback(null);
    try {
      const payload = buildBasePayload("record_atel", Boolean(editedDraft));
      payload.atel_ref = atelRef.trim();
      const res = await runValencyAnalysis({ sourceId, payload }).unwrap();
      setResult(res);
      setAtelRef("");
      setFeedback(
        res.recorded_atel?.url
          ? `Recorded ${res.recorded_atel.atel_label}: ${res.recorded_atel.url}`
          : "Recorded Astronomer's Telegram.",
      );
    } catch {
      // notification handled centrally
    }
  };

  const copyText = (label: string, text: string) => {
    navigator.clipboard.writeText(text);
    setFeedback(`Copied ${label} to clipboard.`);
  };

  const tokensUrl =
    statusData?.tokens_url ??
    "https://hub.valency.io/account/settings#access-tokens";
  const reviewUrl = result?.publish_result?.review_url;
  const profileUrl = result?.publish_result?.profile_url;
  const integrityPending =
    result?.publish_result?.status === "integrity_response_required";
  const matchedWork = result?.publish_result?.match?.work;
  const publishNeedsAction =
    result?.publish_result?.status === "names_not_set" ||
    integrityPending ||
    result?.publish_result?.status === "unchanged" ||
    result?.publish_result?.status === "open_submission_exists";

  return (
    <div>
      <Button secondary size="small" onClick={() => setOpen(true)}>
        <Tooltip title="Draft, review, and publish a TNS AstroNote, Astronomer's Telegram (ATel), GCN Circular, or Valency Hub note">
          <span>Draft Report</span>
        </Tooltip>
      </Button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>Draft &amp; Publish Report ({sourceId})</DialogTitle>
        <DialogContent>
          <Tabs
            value={tab}
            onChange={(_e, next: number) => setTab(next)}
            sx={{ mb: 2, borderBottom: 1, borderColor: "divider" }}
          >
            <Tab label="1. Scope & Draft" />
            <Tab label="2. Review & Edit" disabled={!editedDraft} />
            <Tab label="3. Publish / Export" />
          </Tabs>

          {feedback && (
            <Alert
              severity={publishNeedsAction ? "warning" : "success"}
              onClose={() => setFeedback(null)}
              sx={{ mb: 2 }}
            >
              {feedback}
            </Alert>
          )}

          {tab === 0 && (
            <Stack spacing={2}>
              <Typography variant="body2" color="text.secondary">
                By default, SkyPortal scopes inputs strictly to public data in{" "}
                <strong>{publicGroupName}</strong> (matching TNS/GCN reporting),
                computes verified diagnostics, and drafts a publication-ready{" "}
                <strong>TNS AstroNote</strong>,{" "}
                <strong>Astronomer&apos;s Telegram (ATel)</strong>,{" "}
                <strong>GCN Circular</strong>, or <strong>Valency Hub</strong>{" "}
                note.
              </Typography>

              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <FormControl size="small" sx={{ minWidth: 205 }}>
                  <InputLabel id="pub-channel-label">Target Channel</InputLabel>
                  <Select
                    labelId="pub-channel-label"
                    value={reviewChannel}
                    label="Target Channel"
                    onChange={(e) =>
                      setReviewChannel(
                        e.target.value as PublicationReviewChannel,
                      )
                    }
                  >
                    <MenuItem value="astronote">TNS AstroNote</MenuItem>
                    <MenuItem value="atel">
                      Astronomer&apos;s Telegram (ATel)
                    </MenuItem>
                    <MenuItem value="gcn_circular">GCN Circular</MenuItem>
                    <MenuItem value="valency">Valency Hub Note</MenuItem>
                  </Select>
                </FormControl>

                <FormControl size="small" sx={{ minWidth: 175 }}>
                  <InputLabel id="pub-review-mode-label">
                    Review Gate
                  </InputLabel>
                  <Select
                    labelId="pub-review-mode-label"
                    value={reviewMode}
                    label="Review Gate"
                    onChange={(e) =>
                      setReviewMode(e.target.value as PublicationReviewMode)
                    }
                  >
                    <MenuItem value="advisory">Advisory (warn only)</MenuItem>
                    <MenuItem value="gate">Strict Gate</MenuItem>
                    <MenuItem value="off">Off</MenuItem>
                  </Select>
                </FormControl>

                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeCuratedRefs}
                      onChange={(e) => setIncludeCuratedRefs(e.target.checked)}
                    />
                  }
                  label="Curated citations & paper summaries"
                />
              </Stack>

              {reviewChannel === "astronote" && (
                <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                  <FormControl size="small" sx={{ minWidth: 195 }}>
                    <InputLabel id="astronote-archetype-label">
                      AstroNote Style
                    </InputLabel>
                    <Select
                      labelId="astronote-archetype-label"
                      value={astronoteArchetype}
                      label="AstroNote Style"
                      onChange={(e) =>
                        setAstronoteArchetype(
                          e.target.value as
                            | "auto"
                            | "fast_transient"
                            | "classification"
                            | "followup",
                        )
                      }
                    >
                      <MenuItem value="auto">Auto-detect</MenuItem>
                      <MenuItem value="fast_transient">
                        Fast Transient / LFBOT
                      </MenuItem>
                      <MenuItem value="classification">
                        Discovery &amp; Classification
                      </MenuItem>
                      <MenuItem value="followup">Follow-up Update</MenuItem>
                    </Select>
                  </FormControl>
                  <TextField
                    size="small"
                    label="TNS Source Group (optional)"
                    placeholder="e.g., ZTF"
                    value={sourceGroup}
                    onChange={(e) => setSourceGroup(e.target.value)}
                    sx={{ minWidth: 180 }}
                  />
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={fetchLiveTnsAstronotes}
                        onChange={(e) =>
                          setFetchLiveTnsAstronotes(e.target.checked)
                        }
                      />
                    }
                    label="Check wis-tns.org for prior AstroNotes"
                  />
                </Stack>
              )}

              {reviewChannel === "valency" && updatableWorks.length > 0 && (
                <FormControl size="small" fullWidth>
                  <InputLabel id="valency-target-work-label">
                    Submission Target
                  </InputLabel>
                  <Select
                    labelId="valency-target-work-label"
                    label="Submission Target"
                    value={
                      updatableWorks.some((w) => w.work_id === targetWorkId)
                        ? targetWorkId
                        : ""
                    }
                    onChange={(e) => {
                      setTargetInitialized(true);
                      setTargetWorkId(String(e.target.value));
                    }}
                  >
                    {updatableWorks.map((pub) => (
                      <MenuItem key={pub.work_id} value={pub.work_id}>
                        Update existing paper (v{(pub.version ?? 1) + 1}):{" "}
                        {pub.title ?? pub.permalink_id}
                      </MenuItem>
                    ))}
                    <MenuItem value="">
                      Start a new distinct Valency Hub paper
                    </MenuItem>
                  </Select>
                </FormControl>
              )}

              <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includePhotometry}
                      onChange={(e) => setIncludePhotometry(e.target.checked)}
                    />
                  }
                  label="Photometry"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeLightcurvePlot}
                      disabled={!includePhotometry}
                      onChange={(e) =>
                        setIncludeLightcurvePlot(e.target.checked)
                      }
                    />
                  }
                  label="Light-curve plot"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeColorPanel}
                      disabled={!includePhotometry || !includeLightcurvePlot}
                      onChange={(e) => setIncludeColorPanel(e.target.checked)}
                    />
                  }
                  label="Color-evolution subpanel"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeCutoutPlot}
                      onChange={(e) => setIncludeCutoutPlot(e.target.checked)}
                    />
                  }
                  label="Discovery & host cutout"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includePhaseSpacePlot}
                      disabled={!includePhotometry}
                      onChange={(e) =>
                        setIncludePhaseSpacePlot(e.target.checked)
                      }
                    />
                  }
                  label="Phase-space diagram"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeSpectroscopy}
                      onChange={(e) => setIncludeSpectroscopy(e.target.checked)}
                    />
                  }
                  label="Spectroscopy"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeClassifications}
                      onChange={(e) =>
                        setIncludeClassifications(e.target.checked)
                      }
                    />
                  }
                  label="Classifications"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeGcnEvents}
                      onChange={(e) => setIncludeGcnEvents(e.target.checked)}
                    />
                  }
                  label="GCN associations"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeAnalyses}
                      onChange={(e) => setIncludeAnalyses(e.target.checked)}
                    />
                  }
                  label="Model fits & analyses (Redback/MOSFiT/Fiesta/NGSF/FLARE)"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeAnalysisPlots}
                      disabled={!includeAnalyses}
                      onChange={(e) =>
                        setIncludeAnalysisPlots(e.target.checked)
                      }
                    />
                  }
                  label="Analysis fit plots"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeAgentComments}
                      onChange={(e) =>
                        setIncludeAgentComments(e.target.checked)
                      }
                    />
                  }
                  label="Agent readings (skybot)"
                />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeSummary}
                      onChange={(e) => setIncludeSummary(e.target.checked)}
                    />
                  }
                  label="Existing summary"
                />
                {statusData?.literature_search_enabled && (
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={includeLiterature}
                        onChange={(e) => setIncludeLiterature(e.target.checked)}
                      />
                    }
                    label="Related & analog literature (Valency Bond)"
                  />
                )}
              </Box>

              {statusData?.literature_search_enabled && includeLiterature && (
                <TextField
                  size="small"
                  label="Physical-analog literature query (optional)"
                  placeholder="e.g., relativistic jetted TDE fast blue optical transient"
                  value={analogQuery}
                  onChange={(e) => setAnalogQuery(e.target.value)}
                  fullWidth
                />
              )}

              {(statusData?.available_analysis_services?.length ?? 0) > 0 && (
                <FormControl size="small" fullWidth>
                  <InputLabel id="valency-trigger-fitters-label">
                    Trigger additional SkyPortal fitters on draft (optional)
                  </InputLabel>
                  <Select
                    labelId="valency-trigger-fitters-label"
                    label="Trigger additional SkyPortal fitters on draft (optional)"
                    multiple
                    value={triggerServiceIds}
                    onChange={(e) => {
                      const val = e.target.value;
                      setTriggerServiceIds(
                        Array.isArray(val) ? val.map((v) => Number(v)) : [],
                      );
                    }}
                    renderValue={(selected) => {
                      const services =
                        statusData?.available_analysis_services ?? [];
                      return selected
                        .map(
                          (id) =>
                            services.find((s) => s.id === id)?.display_name ??
                            String(id),
                        )
                        .join(", ");
                    }}
                  >
                    {(statusData?.available_analysis_services ?? []).map(
                      (svc) => (
                        <MenuItem key={svc.id} value={svc.id}>
                          <Checkbox
                            size="small"
                            checked={triggerServiceIds.includes(svc.id)}
                          />
                          {svc.display_name}
                          {svc.already_completed ? " (already completed)" : ""}
                        </MenuItem>
                      ),
                    )}
                  </Select>
                </FormControl>
              )}

              {allGroupIds.length > 0 && (
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={includeNonPublicGroups}
                      onChange={(e) =>
                        setIncludeNonPublicGroups(e.target.checked)
                      }
                    />
                  }
                  label={`Include non-public source groups (${allGroupIds.length} groups — only enable if authorized to publish)`}
                />
              )}

              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                {reviewChannel === "valency" && (
                  <>
                    <FormControl size="small" sx={{ minWidth: 160 }}>
                      <InputLabel id="valency-license-label">
                        License
                      </InputLabel>
                      <Select
                        labelId="valency-license-label"
                        value={license}
                        label="License"
                        onChange={(e) =>
                          setLicense(
                            e.target.value as "CC-BY-4.0" | "CC-BY-SA-4.0",
                          )
                        }
                      >
                        <MenuItem value="CC-BY-4.0">CC-BY-4.0</MenuItem>
                        <MenuItem value="CC-BY-SA-4.0">CC-BY-SA-4.0</MenuItem>
                      </Select>
                    </FormControl>

                    <TextField
                      size="small"
                      label="Valency Primary Field Slug"
                      value={primaryField}
                      onChange={(e) => setPrimaryField(e.target.value)}
                      sx={{ minWidth: 240 }}
                    />
                  </>
                )}

                <FormControlLabel
                  control={
                    <Checkbox
                      checked={useAssistant}
                      onChange={(e) => setUseAssistant(e.target.checked)}
                    />
                  }
                  label={
                    statusData?.assistant_enabled
                      ? `Draft with Assistant (${statusData.assistant_model ?? "configured"})`
                      : "Draft with Assistant (fallback template)"
                  }
                />
              </Stack>

              <TextField
                label="Steering notes for the Assistant (optional)"
                placeholder="e.g., Emphasize the rapid blue rise and request Keck/LRIS spectroscopy"
                multiline
                minRows={2}
                value={authorNotes}
                onChange={(e) => setAuthorNotes(e.target.value)}
                fullWidth
              />

              <TextField
                label="Acknowledgments (optional)"
                placeholder="Facility grants, telescope time awards, or team acknowledgments"
                value={acknowledgments}
                onChange={(e) => setAcknowledgments(e.target.value)}
                fullWidth
                size="small"
              />

              <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 1 }}>
                <Tooltip
                  title={
                    manageSourcesAccess
                      ? ""
                      : "Requires Manage sources permission"
                  }
                >
                  <span>
                    <Button
                      primary
                      disabled={!manageSourcesAccess || isRunning}
                      onClick={handleGenerateDraft}
                    >
                      {isRunning ? (
                        <CircularProgress size={18} color="inherit" />
                      ) : reviewChannel === "astronote" ? (
                        "Generate TNS AstroNote Draft"
                      ) : reviewChannel === "atel" ? (
                        "Generate ATel Draft"
                      ) : reviewChannel === "gcn_circular" ? (
                        "Generate GCN Circular Draft"
                      ) : (
                        "Generate Valency Draft"
                      )}
                    </Button>
                  </span>
                </Tooltip>
              </Box>
            </Stack>
          )}

          {tab === 1 && editedDraft && result && (
            <Stack spacing={2}>
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  gap: 1,
                  flexWrap: "wrap",
                }}
              >
                <Chip
                  size="small"
                  color={
                    editedDraft.draft_mode === "assistant"
                      ? "primary"
                      : "default"
                  }
                  label={
                    editedDraft.draft_mode === "assistant"
                      ? `Assistant draft (${editedDraft.assistant_model ?? "LLM"})`
                      : "Template draft"
                  }
                />
                <Chip
                  size="small"
                  variant="outlined"
                  label={`${result.facts.n_detections} detections / ${result.facts.n_upper_limits} limits`}
                />
                {result.has_cutout_plot && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Cutout figure included"
                  />
                )}
                {result.has_lightcurve_plot && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Light-curve figure included"
                  />
                )}
                {result.has_multiwavelength_lc && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Multi-wavelength LC included"
                  />
                )}
                {result.has_broadband_sed && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Broadband SED included"
                  />
                )}
                {result.has_spectra_plot && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Spectroscopy figure included"
                  />
                )}
                {result.has_phase_space_plot && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Phase-space figure included"
                  />
                )}
                {(result.analysis_plot_count ?? 0) > 0 && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label={`${result.analysis_plot_count} fit figure${result.analysis_plot_count === 1 ? "" : "s"} included`}
                  />
                )}
              </Box>

              <PublicationReviewPanel
                review={result.review}
                reviewGate={result.review_gate}
                reviewMode={reviewMode}
                isRunning={isRunning}
                onRunReview={() => handleRunReview(false)}
                onAutoRevise={() => handleRunReview(true)}
                overrideReview={overrideReview}
                onOverrideReviewChange={setOverrideReview}
                overrideReason={overrideReason}
                onOverrideReasonChange={setOverrideReason}
              />

              {result.verification &&
                (result.verification.passed ? (
                  <Alert severity="success">
                    Automated claim-to-fact verification passed (
                    {result.verification.n_tables} table
                    {result.verification.n_tables === 1 ? "" : "s"},{" "}
                    {result.verification.n_figures} figure
                    {result.verification.n_figures === 1 ? "" : "s"} verified).
                  </Alert>
                ) : (
                  <Alert severity="warning">
                    <Typography variant="subtitle2" gutterBottom>
                      Verification checks flagged{" "}
                      {result.verification.warnings.length} item
                      {result.verification.warnings.length === 1 ? "" : "s"} for
                      astronomer review:
                    </Typography>
                    <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                      {result.verification.warnings.map((w, idx) => (
                        <li key={idx}>
                          <Typography variant="body2">{w}</Typography>
                        </li>
                      ))}
                    </Box>
                  </Alert>
                ))}

              {(result.triggered_analyses?.length ?? 0) > 0 && (
                <Alert severity="info">
                  Triggered SkyPortal analysis service(s):{" "}
                  {(result.triggered_analyses ?? [])
                    .map((t) => `${t.service_name} (${t.status})`)
                    .join(", ")}
                  . Re-generate the draft once jobs complete to include their
                  fitted parameters and plots.
                </Alert>
              )}

              <TextField
                label="Title"
                value={editedDraft.title}
                onChange={(e) =>
                  setEditedDraft({ ...editedDraft, title: e.target.value })
                }
                fullWidth
                size="small"
              />

              <TextField
                label="Abstract"
                value={editedDraft.abstract}
                onChange={(e) =>
                  setEditedDraft({ ...editedDraft, abstract: e.target.value })
                }
                multiline
                minRows={3}
                fullWidth
                size="small"
              />

              {SECTION_FIELDS.map(({ key, label }) => (
                <TextField
                  key={key}
                  label={label}
                  value={editedDraft.sections[key]}
                  onChange={(e) =>
                    setEditedDraft({
                      ...editedDraft,
                      sections: {
                        ...editedDraft.sections,
                        [key]: e.target.value,
                      },
                    })
                  }
                  multiline
                  minRows={2}
                  fullWidth
                  size="small"
                />
              ))}

              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField
                  label="Keywords (comma-separated)"
                  value={keywordsText}
                  onChange={(e) => setKeywordsText(e.target.value)}
                  fullWidth
                  size="small"
                />
                <TextField
                  label="Version notes"
                  value={editedDraft.version_notes}
                  onChange={(e) =>
                    setEditedDraft({
                      ...editedDraft,
                      version_notes: e.target.value,
                    })
                  }
                  fullWidth
                  size="small"
                />
              </Stack>

              <Alert severity="info">
                <strong>Valency Machine Contribution Statement: </strong>
                {editedDraft.machine_contribution.statement}
              </Alert>

              <Box>
                <Stack
                  direction="row"
                  spacing={1}
                  useFlexGap
                  sx={{ flexWrap: "wrap" }}
                >
                  <Button
                    secondary
                    size="small"
                    onClick={() =>
                      setPreviewKind((k) => (k === "tex" ? "none" : "tex"))
                    }
                  >
                    {previewKind === "tex"
                      ? "Hide main.tex"
                      : "Preview main.tex"}
                  </Button>
                  <Button
                    secondary
                    size="small"
                    component="a"
                    href={result.gcn_circular?.webform_url}
                    disabled={!result.gcn_circular?.webform_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    endIcon={<OpenInNewIcon />}
                  >
                    Open in GCN Web Form
                  </Button>
                  {result.atel && (
                    <>
                      <Button
                        secondary
                        size="small"
                        onClick={() =>
                          setPreviewKind((k) =>
                            k === "atel" ? "none" : "atel",
                          )
                        }
                      >
                        {previewKind === "atel"
                          ? "Hide ATel HTML"
                          : `Preview ATel (${result.atel.char_count}/${result.atel.max_chars})`}
                      </Button>
                      <Button
                        secondary
                        size="small"
                        endIcon={<ContentCopyIcon />}
                        onClick={() =>
                          copyText("ATel HTML", result.atel!.copy_text)
                        }
                      >
                        Copy ATel
                      </Button>
                      <Button
                        secondary
                        size="small"
                        component="a"
                        href={result.atel.webform_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        endIcon={<OpenInNewIcon />}
                      >
                        Open ATel Post Form
                      </Button>
                    </>
                  )}
                  <Button
                    secondary
                    size="small"
                    onClick={() =>
                      setPreviewKind((k) => (k === "toml" ? "none" : "toml"))
                    }
                  >
                    {previewKind === "toml"
                      ? "Hide valency.toml"
                      : "Preview valency.toml"}
                  </Button>
                </Stack>
                {previewKind !== "none" && (
                  <Box
                    component="pre"
                    sx={{
                      mt: 1,
                      p: 1.5,
                      maxHeight: 260,
                      overflow: "auto",
                      bgcolor: "action.hover",
                      borderRadius: 1,
                      fontSize: "0.75rem",
                    }}
                  >
                    {previewKind === "tex"
                      ? result.latex
                      : previewKind === "atel"
                        ? result.atel?.copy_text
                        : result.valency_toml}
                  </Box>
                )}
              </Box>

              <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 1 }}>
                <Button secondary onClick={() => setTab(0)}>
                  Back
                </Button>
                <Button primary onClick={() => setTab(2)}>
                  Continue to Submit / Export
                </Button>
              </Box>
            </Stack>
          )}

          {tab === 2 && (
            <Stack spacing={2}>
              {editedDraft && result ? (
                <>
                  <Typography variant="subtitle2">
                    Option A: Submit Draft Directly via Valency CLI API v1
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Creates and finalizes a private draft on Valency Hub via{" "}
                    <code>/api/cli/v1/submissions</code> (publishing still
                    happens on the Valency review page after automated checks).{" "}
                    <Link
                      href={tokensUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      Create a token (Submit papers)
                    </Link>
                    .
                  </Typography>

                  <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
                    <TextField
                      size="small"
                      type="password"
                      fullWidth
                      label={
                        statusData?.direct_publish_enabled
                          ? "Valency CLI Token (optional — overrides server token)"
                          : "Valency CLI Token (tok_...)"
                      }
                      placeholder="tok_..."
                      value={hubToken}
                      onChange={(e) => setHubToken(e.target.value)}
                    />
                    <TextField
                      size="small"
                      label="Revision of Work UUID (optional)"
                      placeholder="UUID for new version"
                      value={targetWorkId}
                      onChange={(e) => setTargetWorkId(e.target.value)}
                      sx={{ minWidth: 230 }}
                    />
                  </Stack>

                  <Stack
                    direction="row"
                    spacing={1}
                    useFlexGap
                    sx={{ flexWrap: "wrap" }}
                  >
                    <Button
                      secondary
                      disabled={
                        !manageSourcesAccess || !canSubmitViaApi || isRunning
                      }
                      onClick={handleDryRun}
                    >
                      Validate (Dry-run)
                    </Button>
                    <Button
                      primary
                      disabled={
                        !manageSourcesAccess || !canSubmitViaApi || isRunning
                      }
                      onClick={handleDirectSubmitDraft}
                    >
                      {isRunning
                        ? "Submitting Draft..."
                        : targetWorkId.trim()
                          ? "Submit New Version to Valency Hub"
                          : "Submit Draft to Valency Hub"}
                    </Button>
                    {profileUrl && (
                      <Button
                        secondary
                        component="a"
                        href={profileUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        endIcon={<OpenInNewIcon />}
                      >
                        Set Profile Name on Valency Hub
                      </Button>
                    )}
                    {reviewUrl && (
                      <Button
                        primary
                        component="a"
                        href={reviewUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        endIcon={<OpenInNewIcon />}
                      >
                        Review &amp; Publish on Valency Hub
                      </Button>
                    )}
                  </Stack>

                  {integrityPending &&
                    result.publish_result?.submission_id &&
                    result.publish_result.finding_id && (
                      <Alert severity="warning">
                        <Stack spacing={1}>
                          <Typography variant="subtitle2">
                            Is this a new version of an existing Valency paper?
                          </Typography>
                          {matchedWork && (
                            <Typography variant="body2">
                              Matched work:{" "}
                              <strong>
                                {matchedWork.title ?? matchedWork.id}
                              </strong>
                              {matchedWork.state
                                ? ` (${matchedWork.state})`
                                : ""}
                              {matchedWork.url && (
                                <>
                                  {" "}
                                  —{" "}
                                  <Link
                                    href={matchedWork.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                  >
                                    View on Valency Hub
                                  </Link>
                                </>
                              )}
                            </Typography>
                          )}
                          <TextField
                            size="small"
                            label="Note (optional — required if confirming as a distinct paper)"
                            placeholder="e.g., Separate follow-up study focusing on late-time spectroscopy"
                            value={integrityNote}
                            onChange={(e) => setIntegrityNote(e.target.value)}
                            fullWidth
                          />
                          <Stack
                            direction="row"
                            spacing={1}
                            useFlexGap
                            sx={{ flexWrap: "wrap" }}
                          >
                            <Button
                              primary
                              size="small"
                              disabled={isRunning || !canSubmitViaApi}
                              onClick={() =>
                                handleResolveIntegrity("new_version")
                              }
                            >
                              Submit as New Version of This Paper
                            </Button>
                            <Button
                              secondary
                              size="small"
                              disabled={
                                isRunning ||
                                !canSubmitViaApi ||
                                !integrityNote.trim()
                              }
                              onClick={() =>
                                handleResolveIntegrity("different_work")
                              }
                            >
                              Confirm as Distinct Paper
                            </Button>
                          </Stack>
                        </Stack>
                      </Alert>
                    )}

                  <Divider />

                  <Typography variant="subtitle2">
                    Option B: Export Bundle for <code>valency submit</code> in
                    Your Terminal
                  </Typography>
                  <Box
                    component="pre"
                    sx={{
                      p: 1,
                      m: 0,
                      overflow: "auto",
                      bgcolor: "action.hover",
                      borderRadius: 1,
                      fontSize: "0.75rem",
                    }}
                  >
                    {result.cli_command}
                  </Box>
                  <Stack
                    direction="row"
                    spacing={1}
                    useFlexGap
                    sx={{ flexWrap: "wrap" }}
                  >
                    <Button
                      primary
                      disabled={!manageSourcesAccess || isRunning}
                      onClick={handleExportZip}
                      endIcon={<DownloadIcon />}
                    >
                      {isRunning
                        ? "Packaging..."
                        : "Download valency.toml + LaTeX ZIP"}
                    </Button>
                    <Button
                      secondary
                      size="small"
                      endIcon={<ContentCopyIcon />}
                      onClick={() =>
                        copyText("valency submit command", result.cli_command)
                      }
                    >
                      Copy Command
                    </Button>
                    <Button
                      secondary
                      size="small"
                      endIcon={<ContentCopyIcon />}
                      onClick={() =>
                        copyText("valency.toml", result.valency_toml)
                      }
                    >
                      Copy valency.toml
                    </Button>
                  </Stack>
                </>
              ) : (
                <Alert severity="info">
                  Generate a draft in Step 1 first to submit or export a{" "}
                  <code>valency.toml</code> bundle, or record an existing
                  Valency Hub link below.
                </Alert>
              )}

              <Divider />

              <Typography variant="subtitle2">
                Post &amp; Record Astronomer&apos;s Telegram (ATel) on{" "}
                {sourceId}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                Copy the formatted HTML telegram, submit with your ATel
                credential at{" "}
                <Link
                  href="https://www.astronomerstelegram.org/?printform"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  astronomerstelegram.org/?printform
                </Link>
                , then record the assigned ATel number below.
              </Typography>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
                {result?.atel && (
                  <Button
                    secondary
                    size="small"
                    endIcon={<ContentCopyIcon />}
                    onClick={() =>
                      copyText("ATel HTML", result.atel!.copy_text)
                    }
                  >
                    Copy ATel ({result.atel.char_count}/{result.atel.max_chars})
                  </Button>
                )}
                <Button
                  secondary
                  size="small"
                  component="a"
                  href="https://www.astronomerstelegram.org/?printform"
                  target="_blank"
                  rel="noopener noreferrer"
                  endIcon={<OpenInNewIcon />}
                >
                  Open ATel Form
                </Button>
                <TextField
                  size="small"
                  fullWidth
                  label="Published ATel Number or URL"
                  placeholder="e.g. 17123 or https://www.astronomerstelegram.org/?read=17123"
                  value={atelRef}
                  onChange={(e) => setAtelRef(e.target.value)}
                />
                <Button
                  secondary
                  disabled={
                    !manageSourcesAccess || !atelRef.trim() || isRunning
                  }
                  onClick={handleRecordAtel}
                >
                  Record ATel
                </Button>
              </Stack>

              <Divider />

              <Typography variant="subtitle2">
                Record Published Valency Hub Work on {sourceId}
              </Typography>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
                <TextField
                  size="small"
                  fullWidth
                  label="Valency Work ID, UUID, or URL"
                  placeholder="vlnc:W_v57sv5av_v1 or https://hub.valency.io/works/W_v57sv5av"
                  value={workRef}
                  onChange={(e) => setWorkRef(e.target.value)}
                />
                <Button
                  primary
                  disabled={
                    !manageSourcesAccess || !workRef.trim() || isRecording
                  }
                  onClick={handleRecordLink}
                >
                  {isRecording ? "Saving..." : "Record Link"}
                </Button>
              </Stack>

              {statusData?.publications &&
                statusData.publications.length > 0 && (
                  <Box>
                    <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
                      Recorded Valency Works &amp; Drafts
                    </Typography>
                    <Stack spacing={0.5}>
                      {statusData.publications.map((pub) => (
                        <Box
                          key={pub.work_id}
                          sx={{
                            display: "flex",
                            alignItems: "center",
                            gap: 1,
                            flexWrap: "wrap",
                          }}
                        >
                          <Link
                            href={pub.url}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {pub.permalink_id}
                          </Link>
                          {pub.version && (
                            <Chip
                              size="small"
                              color="primary"
                              variant="outlined"
                              label={`v${pub.version}`}
                            />
                          )}
                          {pub.title && (
                            <Typography variant="body2" color="text.secondary">
                              — {pub.title}
                            </Typography>
                          )}
                          {pub.status && (
                            <Chip
                              size="small"
                              variant="outlined"
                              label={pub.status}
                            />
                          )}
                          {pub.license && (
                            <Chip size="small" label={pub.license} />
                          )}
                          {uuidRe.test(pub.work_id) && (
                            <Button
                              secondary
                              size="small"
                              onClick={() => {
                                setTargetInitialized(true);
                                setTargetWorkId(pub.work_id);
                                setTab(0);
                                setFeedback(
                                  `Selected ${pub.permalink_id} as update target — generate a refreshed draft to submit v${(pub.version ?? 1) + 1}.`,
                                );
                              }}
                            >
                              Update
                            </Button>
                          )}
                        </Box>
                      ))}
                    </Stack>
                  </Box>
                )}
            </Stack>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
};

export default ValencyPublish;
