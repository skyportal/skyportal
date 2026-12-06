import { useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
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
import Typography from "@mui/material/Typography";
import DownloadIcon from "@mui/icons-material/Download";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";

import Button from "../Button";
import PublicationReviewPanel from "../sharing_service/PublicationReviewPanel";
import {
  useGetGcnValencyStatusQuery,
  useGetGroupValencyStatusQuery,
  useRunGcnValencyReportMutation,
  useRunGroupValencyReportMutation,
  type GcnCircularArchetype,
  type PublicationReviewMode,
  type ValencyReportDraft,
  type ValencyReportPayload,
  type ValencyReportResponse,
} from "../../ducks/valency";

interface ValencyReportDialogProps {
  scope: "gcn" | "group";
  resourceId: string;
  label?: string;
}

const GCN_SECTIONS: Array<{ key: string; label: string }> = [
  { key: "event_overview", label: "Trigger Overview & Localization" },
  {
    key: "localization_and_followup",
    label: "Follow-up Observations & Coverage",
  },
  {
    key: "counterpart_candidates",
    label: "Optical Counterpart Candidates & Vetting",
  },
  {
    key: "conclusions_and_followup",
    label: "Conclusions & Ongoing Follow-up",
  },
];

const GROUP_SECTIONS: Array<{ key: string; label: string }> = [
  { key: "sample_overview", label: "Sample Overview & Selection" },
  { key: "population_properties", label: "Population Properties" },
  { key: "notable_objects", label: "Notable Transients" },
  { key: "summary_and_outlook", label: "Summary & Outlook" },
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

const ValencyReportDialog = ({
  scope,
  resourceId,
  label,
}: ValencyReportDialogProps) => {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState(0);

  const { data: gcnStatus } = useGetGcnValencyStatusQuery(resourceId, {
    skip: !open || scope !== "gcn",
  });
  const { data: groupStatus } = useGetGroupValencyStatusQuery(resourceId, {
    skip: !open || scope !== "group",
  });
  const statusData = scope === "gcn" ? gcnStatus : groupStatus;

  const [runGcnReport, { isLoading: isGcnRunning }] =
    useRunGcnValencyReportMutation();
  const [runGroupReport, { isLoading: isGroupRunning }] =
    useRunGroupValencyReportMutation();
  const isRunning = isGcnRunning || isGroupRunning;

  const [useAssistant, setUseAssistant] = useState(true);
  const [includeLiterature, setIncludeLiterature] = useState(false);
  const [includeCuratedRefs, setIncludeCuratedRefs] = useState(true);
  const [circularArchetype, setCircularArchetype] =
    useState<GcnCircularArchetype>("auto");
  const [collaborationName, setCollaborationName] = useState("");
  const [reviewMode, setReviewMode] =
    useState<PublicationReviewMode>("advisory");
  const [overrideReview, setOverrideReview] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const [includeRejected, setIncludeRejected] = useState(true);
  const [includeSampleGrid, setIncludeSampleGrid] = useState(true);
  const [maxSources, setMaxSources] = useState(12);
  const [classificationFilter, setClassificationFilter] = useState("");
  const [authorNotes, setAuthorNotes] = useState("");
  const [hubToken, setHubToken] = useState("");

  const [result, setResult] = useState<ValencyReportResponse | null>(null);
  const [editedDraft, setEditedDraft] = useState<ValencyReportDraft | null>(
    null,
  );
  const [feedback, setFeedback] = useState<string | null>(null);

  const sectionFields = scope === "gcn" ? GCN_SECTIONS : GROUP_SECTIONS;
  const directPublishEnabled =
    Boolean(statusData?.direct_publish_enabled) || Boolean(hubToken.trim());

  const runAction = async (
    action: "draft" | "review" | "export" | "dry_run" | "publish",
    includeEdited: boolean,
    options: { autoRevise?: boolean } = {},
  ) => {
    setFeedback(null);
    const payload: ValencyReportPayload = {
      action,
      use_assistant: useAssistant,
      include_literature: includeLiterature,
    };
    if (scope === "gcn") {
      payload.include_rejected = includeRejected;
      payload.include_curated_references = includeCuratedRefs;
      payload.include_executed_observations = true;
      payload.circular_archetype = circularArchetype;
      if (collaborationName.trim()) {
        payload.collaboration_name = collaborationName.trim();
      }
      payload.review_mode = reviewMode;
      payload.run_agentic_review = Boolean(
        action === "review" || options.autoRevise,
      );
      payload.auto_revise = Boolean(options.autoRevise);
      payload.override_review = overrideReview;
      if (overrideReason.trim()) {
        payload.override_reason = overrideReason.trim();
      }
    } else {
      payload.include_sample_grid = includeSampleGrid;
      payload.max_sources = maxSources;
      if (classificationFilter.trim()) {
        payload.classification_filter = classificationFilter.trim();
      }
    }
    if (authorNotes.trim()) {
      payload.author_notes = authorNotes.trim();
    }
    if (hubToken.trim() && (action === "dry_run" || action === "publish")) {
      payload.hub_token = hubToken.trim();
    }
    if (includeEdited && editedDraft) {
      payload.draft_override = {
        title: editedDraft.title,
        abstract: editedDraft.abstract,
        sections: { ...editedDraft.sections },
        keywords: editedDraft.keywords,
        version_notes: editedDraft.version_notes,
        draft_mode: editedDraft.draft_mode,
        assistant_model: editedDraft.assistant_model,
        machine_contribution: editedDraft.machine_contribution,
      };
    }

    try {
      const res =
        scope === "gcn"
          ? await runGcnReport({ dateobs: resourceId, payload }).unwrap()
          : await runGroupReport({ groupId: resourceId, payload }).unwrap();
      setResult(res);
      if (action === "draft" || action === "review") {
        setEditedDraft(res.draft);
        setTab(1);
        if (action === "review") {
          setFeedback(
            options.autoRevise
              ? `Auto-revision complete (verdict: ${res.review?.verdict ?? "done"}).`
              : `Referee review complete (verdict: ${res.review?.verdict ?? "done"}).`,
          );
        }
      } else if (action === "export" && res.bundle_base64) {
        downloadBase64Zip(res.bundle_base64, res.filename);
        setFeedback(`Downloaded ${res.filename}.`);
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

  const buttonLabel =
    label ?? (scope === "gcn" ? "Valency GCN Report" : "Valency Sample Digest");

  return (
    <>
      <Button
        secondary
        size="small"
        data-testid={`valency-${scope}-report-button`}
        onClick={() => setOpen(true)}
      >
        {buttonLabel}
      </Button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="md"
        fullWidth
      >
        <DialogTitle>
          {scope === "gcn"
            ? `Valency Multi-Messenger Report — ${resourceId}`
            : `Valency Sample Digest — ${String(statusData?.group_name ?? `Group ${resourceId}`)}`}
        </DialogTitle>
        <DialogContent dividers>
          <Tabs value={tab} onChange={(_e, v) => setTab(v)} sx={{ mb: 2 }}>
            <Tab label="1. Configure & Draft" />
            <Tab label="2. Review & Edit" disabled={!editedDraft} />
            <Tab label="3. Export / Submit" disabled={!result} />
          </Tabs>

          {feedback && (
            <Alert severity="info" sx={{ mb: 2 }}>
              {feedback}
            </Alert>
          )}

          {tab === 0 && (
            <Stack spacing={2}>
              <Typography variant="body2" color="text.secondary">
                {scope === "gcn"
                  ? "Drafts a public GCN-style multi-messenger follow-up report summarizing localizations, follow-up observation plans, and crossmatched optical candidates."
                  : "Drafts a public sample digest summarizing population demographics, individual catalog entries, and a comparative multi-object light-curve grid."}
              </Typography>

              <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={useAssistant}
                      onChange={(e) => setUseAssistant(e.target.checked)}
                    />
                  }
                  label="Draft with Assistant"
                />
                {Boolean(statusData?.literature_search_enabled) && (
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={includeLiterature}
                        onChange={(e) => setIncludeLiterature(e.target.checked)}
                      />
                    }
                    label="Related literature (Valency Bond)"
                  />
                )}
                {scope === "gcn" ? (
                  <>
                    <FormControlLabel
                      control={
                        <Checkbox
                          checked={includeRejected}
                          onChange={(e) => setIncludeRejected(e.target.checked)}
                        />
                      }
                      label="Include rejected candidates & vetting reasons"
                    />
                    <FormControlLabel
                      control={
                        <Checkbox
                          checked={includeCuratedRefs}
                          onChange={(e) =>
                            setIncludeCuratedRefs(e.target.checked)
                          }
                        />
                      }
                      label="Curated citations & paper summaries"
                    />
                  </>
                ) : (
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={includeSampleGrid}
                        onChange={(e) => setIncludeSampleGrid(e.target.checked)}
                      />
                    }
                    label="Comparative light-curve grid figure"
                  />
                )}
              </Box>

              {scope === "gcn" && (
                <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                  <FormControl size="small" sx={{ minWidth: 185 }}>
                    <InputLabel id="gcn-archetype-label">
                      Circular Type
                    </InputLabel>
                    <Select
                      labelId="gcn-archetype-label"
                      value={circularArchetype}
                      label="Circular Type"
                      onChange={(e) =>
                        setCircularArchetype(
                          e.target.value as GcnCircularArchetype,
                        )
                      }
                    >
                      <MenuItem value="auto">Auto-detect</MenuItem>
                      <MenuItem value="discovery">
                        GW Observations / Discovery
                      </MenuItem>
                      <MenuItem value="vetting">
                        Continued Obs / Vetting
                      </MenuItem>
                      <MenuItem value="spectroscopy">
                        Spectroscopic Redshifts
                      </MenuItem>
                      <MenuItem value="icecube">IceCube Neutrino</MenuItem>
                    </Select>
                  </FormControl>

                  <FormControl size="small" sx={{ minWidth: 175 }}>
                    <InputLabel id="gcn-review-mode-label">
                      Review Gate
                    </InputLabel>
                    <Select
                      labelId="gcn-review-mode-label"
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

                  <TextField
                    size="small"
                    label="Collaboration (optional)"
                    placeholder="e.g., the ZTF and GROWTH collaborations"
                    value={collaborationName}
                    onChange={(e) => setCollaborationName(e.target.value)}
                    fullWidth
                  />
                </Stack>
              )}

              {scope === "group" && (
                <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                  <TextField
                    size="small"
                    type="number"
                    label="Max sources (1-30)"
                    value={maxSources}
                    onChange={(e) =>
                      setMaxSources(
                        Math.min(30, Math.max(1, Number(e.target.value) || 12)),
                      )
                    }
                    sx={{ width: 170 }}
                  />
                  <TextField
                    size="small"
                    label="Classification filter (optional)"
                    placeholder="e.g., SN Ia, TDE"
                    value={classificationFilter}
                    onChange={(e) => setClassificationFilter(e.target.value)}
                    fullWidth
                  />
                </Stack>
              )}

              <TextField
                label="Steering notes (optional)"
                multiline
                minRows={2}
                value={authorNotes}
                onChange={(e) => setAuthorNotes(e.target.value)}
                fullWidth
              />

              <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
                <Button
                  primary
                  disabled={isRunning}
                  onClick={() => runAction("draft", false)}
                >
                  {isRunning ? (
                    <CircularProgress size={18} color="inherit" />
                  ) : (
                    "Generate Valency Draft"
                  )}
                </Button>
              </Box>
            </Stack>
          )}

          {tab === 1 && editedDraft && result && (
            <Stack spacing={2}>
              <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
                <Chip
                  size="small"
                  label={
                    editedDraft.draft_mode === "assistant"
                      ? `Assistant (${editedDraft.assistant_model ?? "LLM"})`
                      : "Template draft"
                  }
                />
                {result.has_sample_grid && (
                  <Chip
                    size="small"
                    variant="outlined"
                    label="Sample grid figure included"
                  />
                )}
              </Box>

              {scope === "gcn" && (
                <>
                  <PublicationReviewPanel
                    review={result.review}
                    reviewGate={result.review_gate}
                    reviewMode={reviewMode}
                    isRunning={isRunning}
                    onRunReview={() => runAction("review", true)}
                    onAutoRevise={() =>
                      runAction("review", true, { autoRevise: true })
                    }
                    overrideReview={overrideReview}
                    onOverrideReviewChange={setOverrideReview}
                    overrideReason={overrideReason}
                    onOverrideReasonChange={setOverrideReason}
                  />
                  <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
                    <Button
                      secondary
                      size="small"
                      component="a"
                      href={`https://gcn.nasa.gov/circulars/new?${new URLSearchParams(
                        {
                          subject: (editedDraft.title || "").trim(),
                          body: [
                            editedDraft.abstract,
                            ...Object.values(editedDraft.sections ?? {}),
                          ]
                            .map((s) => (s || "").trim())
                            .filter(Boolean)
                            .join("\n\n")
                            .slice(0, 5500),
                        },
                      ).toString()}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      endIcon={<OpenInNewIcon />}
                    >
                      Open in GCN Web Form
                    </Button>
                  </Box>
                </>
              )}

              {result.verification &&
                (result.verification.passed ? (
                  <Alert severity="success">
                    Automated claim-to-fact verification passed (
                    {result.verification.n_tables} table
                    {result.verification.n_tables === 1 ? "" : "s"},{" "}
                    {result.verification.n_figures} figure
                    {result.verification.n_figures === 1 ? "" : "s"}).
                  </Alert>
                ) : (
                  <Alert severity="warning">
                    <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                      {result.verification.warnings.map((w, idx) => (
                        <li key={idx}>
                          <Typography variant="body2">{w}</Typography>
                        </li>
                      ))}
                    </Box>
                  </Alert>
                ))}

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
                label="Abstract"
                multiline
                minRows={3}
                fullWidth
                value={editedDraft.abstract}
                onChange={(e) =>
                  setEditedDraft({ ...editedDraft, abstract: e.target.value })
                }
              />
              {sectionFields.map(({ key, label: secLabel }) => (
                <TextField
                  key={key}
                  label={secLabel}
                  multiline
                  minRows={3}
                  fullWidth
                  value={editedDraft.sections[key] ?? ""}
                  onChange={(e) =>
                    setEditedDraft({
                      ...editedDraft,
                      sections: {
                        ...editedDraft.sections,
                        [key]: e.target.value,
                      },
                    })
                  }
                />
              ))}

              <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
                <Button primary onClick={() => setTab(2)}>
                  Continue to Export / Submit
                </Button>
              </Box>
            </Stack>
          )}

          {tab === 2 && result && (
            <Stack spacing={2}>
              <TextField
                size="small"
                type="password"
                label="Valency Hub CLI Token (optional — never stored)"
                value={hubToken}
                onChange={(e) => setHubToken(e.target.value)}
                fullWidth
              />

              <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
                <Button
                  secondary
                  disabled={isRunning}
                  endIcon={<DownloadIcon />}
                  onClick={() => runAction("export", true)}
                >
                  Download Valency Bundle (.zip)
                </Button>
                <Button
                  secondary
                  disabled={isRunning || !directPublishEnabled}
                  onClick={() => runAction("dry_run", true)}
                >
                  Validate with Valency Hub (Dry Run)
                </Button>
                <Button
                  primary
                  disabled={isRunning || !directPublishEnabled}
                  onClick={() => runAction("publish", true)}
                >
                  Submit Draft to Valency Hub
                </Button>
              </Box>

              {result.publish_result?.review_url && (
                <Alert severity="success">
                  Draft ready on Valency Hub:{" "}
                  <Link
                    href={result.publish_result.review_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open review page <OpenInNewIcon fontSize="inherit" />
                  </Link>
                </Alert>
              )}

              <Typography variant="caption" color="text.secondary">
                CLI command: <code>{result.cli_command}</code>
              </Typography>
            </Stack>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
};

export default ValencyReportDialog;
