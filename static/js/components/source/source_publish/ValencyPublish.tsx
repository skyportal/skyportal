import { useEffect, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import CircularProgress from "@mui/material/CircularProgress";
import DialogContent from "@mui/material/DialogContent";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import InputLabel from "@mui/material/InputLabel";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import Step from "@mui/material/Step";
import StepButton from "@mui/material/StepButton";
import Stepper from "@mui/material/Stepper";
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
  { key: "discovery_and_observations", label: "Discovery and observations" },
  { key: "photometry_and_spectroscopy", label: "Photometry and spectroscopy" },
  { key: "interpretation", label: "Host and interpretation" },
  { key: "followup_recommendations", label: "Follow-up recommendations" },
];

const preSx = {
  m: 0,
  p: 1.5,
  overflow: "auto",
  whiteSpace: "pre-wrap",
  bgcolor: "action.hover",
  borderRadius: 1,
  fontSize: "0.75rem",
};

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

  const [tab, setTab] = useState(0);

  const { data: statusData } = useGetValencyStatusQuery(sourceId);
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
  const [previewKind, setPreviewKind] = useState<"none" | "tex" | "toml">(
    "none",
  );

  // Direct Valency Hub CLI v1 submission state
  const [hubToken, setHubToken] = useState("");
  const [targetWorkId, setTargetWorkId] = useState("");
  const [targetInitialized, setTargetInitialized] = useState(false);
  const [integrityNote, setIntegrityNote] = useState("");

  const [publishedRef, setPublishedRef] = useState("");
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
  const privateGroups = sourceGroups.filter((g) => g.name !== publicGroupName);
  const withAssistant = Boolean(statusData?.assistant_enabled) && useAssistant;
  const canSubmitViaApi =
    Boolean(statusData?.direct_publish_enabled) || Boolean(hubToken.trim());

  const buildBasePayload = (
    action:
      | "draft"
      | "review"
      | "export"
      | "dry_run"
      | "publish"
      | "record_astronote"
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
    if (
      action === "draft" &&
      !includeEditedDraft &&
      triggerServiceIds.length > 0
    ) {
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

  const goToStep = async (step: number) => {
    if (
      step === 2 &&
      editedDraft &&
      result &&
      (editedDraft !== result.draft ||
        keywordsText !== result.draft.keywords.join(", "))
    ) {
      setFeedback(null);
      try {
        const res = await runValencyAnalysis({
          sourceId,
          payload: buildBasePayload("draft", true),
        }).unwrap();
        setResult(res);
        setEditedDraft(res.draft);
        setKeywordsText(res.draft.keywords.join(", "));
      } catch {
        return;
      }
    }
    setTab(step);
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
      setFeedback(autoRevise ? "Draft revised." : "Review done.");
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
        setFeedback(`Downloaded ${res.filename}.`);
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

  const handleRecord = async () => {
    const ref = publishedRef.trim();
    setFeedback(null);
    try {
      if (reviewChannel === "valency") {
        const payload: ValencyRecordPayload = {
          work_ref: ref,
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
        setFeedback(`Recorded ${recorded.permalink_id}.`);
      } else {
        const isAtel = reviewChannel === "atel";
        const res = await runValencyAnalysis({
          sourceId,
          payload: {
            ...buildBasePayload(
              isAtel ? "record_atel" : "record_astronote",
              Boolean(editedDraft),
            ),
            ...(isAtel ? { atel_ref: ref } : { astronote_ref: ref }),
          },
        }).unwrap();
        setResult(res);
        setFeedback(
          isAtel
            ? `Recorded ${res.recorded_atel?.atel_label ?? ref}.`
            : `Recorded AstroNote ${res.recorded_astronote?.astronote_id ?? ref}.`,
        );
      }
      setPublishedRef("");
    } catch {
      // notification handled centrally
    }
  };

  const copyText = (label: string, text: string) => {
    navigator.clipboard.writeText(text);
    setFeedback(`Copied the ${label}.`);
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

  const figures = [
    result?.has_cutout_plot && "cutout",
    result?.has_lightcurve_plot && "light curve",
    result?.has_multiwavelength_lc && "multi-wavelength light curve",
    result?.has_broadband_sed && "broadband SED",
    result?.has_spectra_plot && "spectra",
    result?.has_phase_space_plot && "phase space",
    result?.analysis_plot_count &&
      `${result.analysis_plot_count} model fit${result.analysis_plot_count === 1 ? "" : "s"}`,
  ].filter(Boolean);

  const webForm = {
    astronote: {
      site: "TNS",
      text: result?.tns_astronote?.copy_text,
      url: result?.tns_astronote?.webform_url,
    },
    atel: {
      site: "ATel",
      text: result?.atel?.copy_text,
      url: result?.atel?.webform_url,
    },
    gcn_circular: {
      site: "GCN",
      text:
        result?.gcn_circular &&
        `${result.gcn_circular.subject}\n\n${result.gcn_circular.body}`,
      url: result?.gcn_circular?.webform_url,
    },
    valency: null,
  }[reviewChannel];

  const publishedRefField = {
    astronote: { label: "AstroNote ID or URL", placeholder: "2026-142" },
    atel: { label: "ATel number or URL", placeholder: "17123" },
    gcn_circular: null,
    valency: {
      label: "Valency work ID or URL",
      placeholder: "vlnc:W_v57sv5av_v1",
    },
  }[reviewChannel];

  const contentColumns = [
    {
      title: "Data",
      options: [
        {
          label: "Photometry",
          checked: includePhotometry,
          onChange: setIncludePhotometry,
        },
        {
          label: "Spectroscopy",
          checked: includeSpectroscopy,
          onChange: setIncludeSpectroscopy,
        },
        {
          label: "Classifications",
          checked: includeClassifications,
          onChange: setIncludeClassifications,
        },
        {
          label: "Model fits and analyses",
          checked: includeAnalyses,
          onChange: setIncludeAnalyses,
        },
        {
          label: "GCN events",
          checked: includeGcnEvents,
          onChange: setIncludeGcnEvents,
        },
      ],
    },
    {
      title: "Figures",
      options: [
        {
          label: "Light curve",
          checked: includeLightcurvePlot,
          onChange: setIncludeLightcurvePlot,
          disabled: !includePhotometry,
        },
        {
          label: "Color evolution",
          checked: includeColorPanel,
          onChange: setIncludeColorPanel,
          disabled: !includePhotometry || !includeLightcurvePlot,
        },
        {
          label: "Phase-space diagram",
          checked: includePhaseSpacePlot,
          onChange: setIncludePhaseSpacePlot,
          disabled: !includePhotometry,
        },
        {
          label: "Model fits",
          checked: includeAnalysisPlots,
          onChange: setIncludeAnalysisPlots,
          disabled: !includeAnalyses,
        },
        {
          label: "Discovery and host cutout",
          checked: includeCutoutPlot,
          onChange: setIncludeCutoutPlot,
        },
      ],
    },
    {
      title: "Context",
      options: [
        {
          label: "Source summary",
          checked: includeSummary,
          onChange: setIncludeSummary,
        },
        {
          label: "Bot comments",
          checked: includeAgentComments,
          onChange: setIncludeAgentComments,
        },
        {
          label: "Curated citations",
          checked: includeCuratedRefs,
          onChange: setIncludeCuratedRefs,
        },
        ...(statusData?.literature_search_enabled
          ? [
              {
                label: "Related literature",
                checked: includeLiterature,
                onChange: setIncludeLiterature,
              },
            ]
          : []),
        ...(reviewChannel === "astronote"
          ? [
              {
                label: "Earlier AstroNotes on TNS",
                checked: fetchLiveTnsAstronotes,
                onChange: setFetchLiveTnsAstronotes,
              },
            ]
          : []),
      ],
    },
  ];

  return (
    <DialogContent>
      <Stepper nonLinear activeStep={tab} sx={{ mb: 3 }}>
        {["Draft", "Review", "Publish"].map((label, index) => (
          <Step
            key={label}
            disabled={isRunning || (index === 1 && !editedDraft)}
          >
            <StepButton onClick={() => goToStep(index)}>{label}</StepButton>
          </Step>
        ))}
      </Stepper>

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
        <Stack spacing={3}>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" },
              gap: 2,
            }}
          >
            <FormControl size="small">
              <InputLabel id="pub-channel-label">Report type</InputLabel>
              <Select
                labelId="pub-channel-label"
                value={reviewChannel}
                label="Report type"
                onChange={(e) => {
                  setReviewChannel(e.target.value as PublicationReviewChannel);
                  setPublishedRef("");
                }}
              >
                <MenuItem value="astronote">TNS AstroNote</MenuItem>
                <MenuItem value="atel">
                  Astronomer&apos;s Telegram (ATel)
                </MenuItem>
                <MenuItem value="gcn_circular">GCN Circular</MenuItem>
                <MenuItem value="valency">Valency Hub note</MenuItem>
              </Select>
            </FormControl>

            <FormControl size="small">
              <InputLabel id="pub-review-mode-label">
                Automatic review
              </InputLabel>
              <Select
                labelId="pub-review-mode-label"
                value={reviewMode}
                label="Automatic review"
                onChange={(e) =>
                  setReviewMode(e.target.value as PublicationReviewMode)
                }
              >
                <MenuItem value="advisory">Warn only</MenuItem>
                <MenuItem value="gate">Block if it finds problems</MenuItem>
                <MenuItem value="off">Off</MenuItem>
              </Select>
            </FormControl>

            {reviewChannel === "astronote" && (
              <>
                <FormControl size="small">
                  <InputLabel id="astronote-archetype-label">Style</InputLabel>
                  <Select
                    labelId="astronote-archetype-label"
                    value={astronoteArchetype}
                    label="Style"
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
                      Fast transient / LFBOT
                    </MenuItem>
                    <MenuItem value="classification">
                      Discovery and classification
                    </MenuItem>
                    <MenuItem value="followup">Follow-up update</MenuItem>
                  </Select>
                </FormControl>
                <TextField
                  size="small"
                  label="TNS source group (optional)"
                  placeholder="ZTF"
                  value={sourceGroup}
                  onChange={(e) => setSourceGroup(e.target.value)}
                />
              </>
            )}

            {reviewChannel === "valency" && (
              <>
                <FormControl size="small">
                  <InputLabel id="valency-license-label">License</InputLabel>
                  <Select
                    labelId="valency-license-label"
                    value={license}
                    label="License"
                    onChange={(e) =>
                      setLicense(e.target.value as "CC-BY-4.0" | "CC-BY-SA-4.0")
                    }
                  >
                    <MenuItem value="CC-BY-4.0">CC-BY-4.0</MenuItem>
                    <MenuItem value="CC-BY-SA-4.0">CC-BY-SA-4.0</MenuItem>
                  </Select>
                </FormControl>
                <TextField
                  size="small"
                  label="Primary field"
                  value={primaryField}
                  onChange={(e) => setPrimaryField(e.target.value)}
                />
                {updatableWorks.length > 0 && (
                  <FormControl size="small" sx={{ gridColumn: "1 / -1" }}>
                    <InputLabel id="valency-target-work-label" shrink>
                      Submit as
                    </InputLabel>
                    <Select
                      labelId="valency-target-work-label"
                      label="Submit as"
                      displayEmpty
                      notched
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
                          Version {(pub.version ?? 1) + 1} of{" "}
                          {pub.title ?? pub.permalink_id}
                        </MenuItem>
                      ))}
                      <MenuItem value="">New paper</MenuItem>
                    </Select>
                  </FormControl>
                )}
              </>
            )}
          </Box>

          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", sm: "repeat(3, 1fr)" },
              columnGap: 2,
              rowGap: 1,
            }}
          >
            {contentColumns.map(({ title, options }) => (
              <Stack key={title}>
                <Typography variant="subtitle2">{title}</Typography>
                {options.map(({ label, checked, onChange, disabled }) => (
                  <FormControlLabel
                    key={label}
                    label={label}
                    disabled={Boolean(disabled)}
                    slotProps={{ typography: { variant: "body2" } }}
                    control={
                      <Checkbox
                        size="small"
                        checked={checked}
                        onChange={(e) => onChange(e.target.checked)}
                      />
                    }
                  />
                ))}
              </Stack>
            ))}
            <Box sx={{ gridColumn: "1 / -1" }}>
              <Typography variant="body2" color="text.secondary">
                Uses the data shared with {publicGroupName}.
              </Typography>
              {privateGroups.length > 0 && (
                <FormControlLabel
                  label={`Also use data from ${privateGroups.map((g) => g.name).join(", ")} (only if you may publish it)`}
                  slotProps={{ typography: { variant: "body2" } }}
                  control={
                    <Checkbox
                      size="small"
                      checked={includeNonPublicGroups}
                      onChange={(e) =>
                        setIncludeNonPublicGroups(e.target.checked)
                      }
                    />
                  }
                />
              )}
            </Box>
          </Box>

          <Stack spacing={2}>
            {statusData?.literature_search_enabled && includeLiterature && (
              <TextField
                size="small"
                label="Similar objects to look for in the literature (optional)"
                placeholder="relativistic jetted TDE, fast blue optical transient"
                value={analogQuery}
                onChange={(e) => setAnalogQuery(e.target.value)}
                fullWidth
              />
            )}

            {(statusData?.available_analysis_services?.length ?? 0) > 0 && (
              <FormControl size="small" fullWidth>
                <InputLabel id="valency-trigger-fitters-label">
                  Start new fits (optional)
                </InputLabel>
                <Select
                  labelId="valency-trigger-fitters-label"
                  label="Start new fits (optional)"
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

            {statusData?.assistant_enabled && (
              <Box>
                <FormControlLabel
                  label={
                    statusData.assistant_model
                      ? `Write with the assistant (${statusData.assistant_model})`
                      : "Write with the assistant"
                  }
                  slotProps={{ typography: { variant: "body2" } }}
                  control={
                    <Checkbox
                      size="small"
                      checked={useAssistant}
                      onChange={(e) => setUseAssistant(e.target.checked)}
                    />
                  }
                />
              </Box>
            )}

            <TextField
              size="small"
              label={
                withAssistant
                  ? "Instructions for the assistant (optional)"
                  : "Text to add to the draft (optional)"
              }
              placeholder={
                withAssistant
                  ? "Emphasize the rapid blue rise and request Keck/LRIS spectroscopy"
                  : ""
              }
              multiline
              minRows={2}
              value={authorNotes}
              onChange={(e) => setAuthorNotes(e.target.value)}
              fullWidth
            />

            <TextField
              size="small"
              label="Acknowledgments (optional)"
              value={acknowledgments}
              onChange={(e) => setAcknowledgments(e.target.value)}
              fullWidth
            />
          </Stack>

          <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
            <Tooltip
              title={
                manageSourcesAccess ? "" : "Requires Manage sources permission"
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
                  ) : (
                    "Generate draft"
                  )}
                </Button>
              </span>
            </Tooltip>
          </Box>
        </Stack>
      )}

      {tab === 1 && editedDraft && result && (
        <Stack spacing={2}>
          <Typography variant="body2">
            {[
              editedDraft.draft_mode === "assistant"
                ? `Written by the assistant (${editedDraft.assistant_model ?? "LLM"})`
                : "Written from a template",
              `${result.facts.n_detections} detections, ${result.facts.n_upper_limits} upper limits`,
              figures.length > 0
                ? `Figures: ${figures.join(", ")}`
                : "No figures",
            ].join(" · ")}
          </Typography>

          <PublicationReviewPanel
            review={result.review}
            reviewGate={result.review_gate}
            reviewMode={reviewMode}
            isRunning={isRunning}
            onRunReview={() => handleRunReview(false)}
            onAutoRevise={
              statusData?.assistant_enabled
                ? () => handleRunReview(true)
                : undefined
            }
            overrideReview={overrideReview}
            onOverrideReviewChange={setOverrideReview}
            overrideReason={overrideReason}
            onOverrideReasonChange={setOverrideReason}
          />

          {result.verification && !result.verification.passed && (
            <Alert severity="warning">
              <Typography variant="subtitle2">
                Check before publishing
              </Typography>
              <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                {result.verification.warnings.map((w, idx) => (
                  <li key={idx}>{w}</li>
                ))}
              </Box>
            </Alert>
          )}

          {(result.triggered_analyses?.length ?? 0) > 0 && (
            <Alert severity="info">
              Started{" "}
              {(result.triggered_analyses ?? [])
                .map((t) => `${t.service_name} (${t.status})`)
                .join(", ")}
              . Generate the draft again once they finish to include them.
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
            minRows={2}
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
            {reviewChannel === "valency" && (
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
            )}
          </Stack>

          {reviewChannel === "valency" && (
            <Typography variant="body2">
              AI statement: {editedDraft.machine_contribution.statement}
            </Typography>
          )}

          <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 1 }}>
            <Button secondary disabled={isRunning} onClick={() => setTab(0)}>
              Back
            </Button>
            <Button primary disabled={isRunning} onClick={() => goToStep(2)}>
              {isRunning ? (
                <CircularProgress size={18} color="inherit" />
              ) : (
                "Continue"
              )}
            </Button>
          </Box>
        </Stack>
      )}

      {tab === 2 && (
        <Stack spacing={3}>
          {!editedDraft && (
            <Alert severity="info">
              {publishedRefField
                ? "Generate a draft first, or record a report that is already published."
                : "Generate a draft first."}
            </Alert>
          )}

          {editedDraft && result && webForm && (
            <Stack spacing={2}>
              <Typography variant="body2">
                {reviewChannel !== "gcn_circular"
                  ? `Copy the text, post it on ${webForm.site}, then record it below.`
                  : result.gcn_circular?.truncated
                    ? "The text is too long to be filled in for you: copy it into the GCN form."
                    : "The GCN form opens with the text filled in."}
              </Typography>
              <Box component="pre" sx={{ ...preSx, maxHeight: 320 }}>
                {webForm.text}
              </Box>
              {reviewChannel === "atel" &&
                result.atel &&
                !result.atel.within_char_limit && (
                  <Alert severity="warning">
                    {result.atel.char_count} characters, ATel accepts{" "}
                    {result.atel.max_chars}.
                  </Alert>
                )}
              <Stack
                direction="row"
                spacing={1}
                useFlexGap
                sx={{ flexWrap: "wrap" }}
              >
                <Button
                  primary
                  component="a"
                  href={webForm.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  endIcon={<OpenInNewIcon />}
                >
                  Open {webForm.site} form
                </Button>
                <Button
                  secondary
                  endIcon={<ContentCopyIcon />}
                  onClick={() => copyText("text", webForm.text ?? "")}
                >
                  Copy text
                </Button>
                <Button
                  secondary
                  disabled={!manageSourcesAccess || isRunning}
                  onClick={handleExportZip}
                  endIcon={<DownloadIcon />}
                >
                  Download figures and LaTeX
                </Button>
              </Stack>
            </Stack>
          )}

          {editedDraft && result && reviewChannel === "valency" && (
            <>
              <Stack spacing={2}>
                <Typography variant="body2">
                  This creates a private draft that you publish on Valency Hub.{" "}
                  <Link
                    href={tokensUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Create a token
                  </Link>
                </Typography>

                <Box
                  sx={{
                    display: "grid",
                    gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" },
                    gap: 2,
                  }}
                >
                  <TextField
                    size="small"
                    type="password"
                    label={
                      statusData?.direct_publish_enabled
                        ? "Valency token (optional)"
                        : "Valency token"
                    }
                    placeholder="tok_..."
                    value={hubToken}
                    onChange={(e) => setHubToken(e.target.value)}
                  />
                  <TextField
                    size="small"
                    label="UUID of the paper to update (optional)"
                    value={targetWorkId}
                    onChange={(e) => setTargetWorkId(e.target.value)}
                  />
                </Box>

                <Stack
                  direction="row"
                  spacing={1}
                  useFlexGap
                  sx={{ flexWrap: "wrap" }}
                >
                  <Button
                    primary
                    disabled={
                      !manageSourcesAccess || !canSubmitViaApi || isRunning
                    }
                    onClick={handleDirectSubmitDraft}
                  >
                    {targetWorkId.trim() ? "Submit new version" : "Submit"}
                  </Button>
                  <Button
                    secondary
                    disabled={
                      !manageSourcesAccess || !canSubmitViaApi || isRunning
                    }
                    onClick={handleDryRun}
                  >
                    Check without submitting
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
                      Set your name on Valency Hub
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
                      Publish on Valency Hub
                    </Button>
                  )}
                </Stack>

                {integrityPending &&
                  result.publish_result?.submission_id &&
                  result.publish_result.finding_id && (
                    <Alert severity="warning">
                      <Stack spacing={1}>
                        <Typography variant="subtitle2">
                          Is this a new version of an existing paper?
                        </Typography>
                        {matchedWork && (
                          <Typography variant="body2">
                            {matchedWork.title ?? matchedWork.id}
                            {matchedWork.state
                              ? ` (${matchedWork.state})`
                              : ""}{" "}
                            {matchedWork.url && (
                              <Link
                                href={matchedWork.url}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                View on Valency Hub
                              </Link>
                            )}
                          </Typography>
                        )}
                        <TextField
                          size="small"
                          label="Why it is a different paper (required if it is)"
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
                            New version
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
                            Different paper
                          </Button>
                        </Stack>
                      </Stack>
                    </Alert>
                  )}
              </Stack>

              <Stack spacing={1}>
                <Typography variant="subtitle2">
                  Or submit from your terminal
                </Typography>
                <Box component="pre" sx={preSx}>
                  {result.cli_command}
                </Box>
                <Stack
                  direction="row"
                  spacing={1}
                  useFlexGap
                  sx={{ flexWrap: "wrap" }}
                >
                  <Button
                    secondary
                    disabled={!manageSourcesAccess || isRunning}
                    onClick={handleExportZip}
                    endIcon={<DownloadIcon />}
                  >
                    Download ZIP
                  </Button>
                  <Button
                    secondary
                    endIcon={<ContentCopyIcon />}
                    onClick={() => copyText("command", result.cli_command)}
                  >
                    Copy command
                  </Button>
                  <Button
                    secondary
                    onClick={() =>
                      setPreviewKind((k) => (k === "tex" ? "none" : "tex"))
                    }
                  >
                    {previewKind === "tex" ? "Hide" : "Show"} main.tex
                  </Button>
                  <Button
                    secondary
                    onClick={() =>
                      setPreviewKind((k) => (k === "toml" ? "none" : "toml"))
                    }
                  >
                    {previewKind === "toml" ? "Hide" : "Show"} valency.toml
                  </Button>
                </Stack>
                {previewKind !== "none" && (
                  <Box component="pre" sx={{ ...preSx, maxHeight: 320 }}>
                    {previewKind === "tex" ? result.latex : result.valency_toml}
                  </Box>
                )}
              </Stack>
            </>
          )}

          {publishedRefField && (
            <Stack spacing={1}>
              <Typography variant="subtitle2">
                Record the published report on {sourceId}
              </Typography>
              <Stack direction="row" spacing={1}>
                <TextField
                  size="small"
                  fullWidth
                  label={publishedRefField.label}
                  placeholder={publishedRefField.placeholder}
                  value={publishedRef}
                  onChange={(e) => setPublishedRef(e.target.value)}
                />
                <Button
                  secondary
                  disabled={
                    !manageSourcesAccess ||
                    !publishedRef.trim() ||
                    isRunning ||
                    isRecording
                  }
                  onClick={handleRecord}
                >
                  Record
                </Button>
              </Stack>
            </Stack>
          )}

          {reviewChannel === "valency" &&
            (statusData?.publications?.length ?? 0) > 0 && (
              <Stack spacing={1}>
                <Typography variant="subtitle2">Recorded papers</Typography>
                {(statusData?.publications ?? []).map((pub) => (
                  <Box
                    key={pub.work_id}
                    sx={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 1,
                    }}
                  >
                    <Box>
                      <Link
                        href={pub.url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {pub.title ?? pub.permalink_id}
                      </Link>
                      <Typography variant="body2">
                        {[
                          pub.title && pub.permalink_id,
                          pub.version && `version ${pub.version}`,
                          pub.status,
                          pub.license,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </Typography>
                    </Box>
                    {uuidRe.test(pub.work_id) && (
                      <Button
                        secondary
                        size="small"
                        onClick={() => {
                          setTargetInitialized(true);
                          setTargetWorkId(pub.work_id);
                          setTab(0);
                          setFeedback(
                            `Generate a draft to submit version ${(pub.version ?? 1) + 1} of ${pub.permalink_id}.`,
                          );
                        }}
                      >
                        Update
                      </Button>
                    )}
                  </Box>
                ))}
              </Stack>
            )}
        </Stack>
      )}
    </DialogContent>
  );
};

export default ValencyPublish;
