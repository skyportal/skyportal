import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import FormControlLabel from "@mui/material/FormControlLabel";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import Button from "../Button";
import type {
  PublicationReview,
  PublicationReviewGate,
  PublicationReviewMode,
} from "../../ducks/publicationReports";

interface PublicationReviewPanelProps {
  review?: PublicationReview | null | undefined;
  reviewGate?: PublicationReviewGate | null | undefined;
  reviewMode: PublicationReviewMode;
  isRunning?: boolean;
  onRunReview?: () => void;
  onAutoRevise?: () => void;
  overrideReview?: boolean;
  onOverrideReviewChange?: (checked: boolean) => void;
  overrideReason?: string;
  onOverrideReasonChange?: (reason: string) => void;
}

const VERDICT_META: Record<
  PublicationReview["verdict"],
  { severity: "success" | "warning" | "error"; label: string }
> = {
  approve: { severity: "success", label: "Referee Approved" },
  revise: { severity: "warning", label: "Revision Recommended" },
  block: { severity: "error", label: "Blocked by Pre-Publication Gate" },
};

const SEVERITY_COLOR: Record<
  "blocker" | "major" | "minor",
  "error" | "warning" | "info"
> = {
  blocker: "error",
  major: "warning",
  minor: "info",
};

const PublicationReviewPanel = ({
  review,
  reviewGate,
  reviewMode,
  isRunning = false,
  onRunReview,
  onAutoRevise,
  overrideReview = false,
  onOverrideReviewChange,
  overrideReason = "",
  onOverrideReasonChange,
}: PublicationReviewPanelProps) => {
  if (!review && !onRunReview) {
    return null;
  }

  const meta = review ? VERDICT_META[review.verdict] : null;
  const hasBlockers = Boolean(
    review && (review.verdict === "block" || (review.counts?.blocker ?? 0) > 0),
  );

  return (
    <Box
      sx={{
        p: 1.5,
        borderRadius: 1.5,
        border: "1px solid",
        borderColor: "divider",
      }}
    >
      <Stack spacing={1.25}>
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 1,
          }}
        >
          <Stack
            direction="row"
            spacing={1}
            sx={{ alignItems: "center", flexWrap: "wrap" }}
          >
            <Typography variant="subtitle2">Pre-Publication Review</Typography>
            {review && meta && (
              <Chip size="small" color={meta.severity} label={meta.label} />
            )}
            {review?.agentic_ran && (
              <Chip
                size="small"
                variant="outlined"
                label={`Referee: ${review.reviewer_model ?? "Assistant"}`}
              />
            )}
            {(review?.revisions_applied ?? 0) > 0 && (
              <Chip
                size="small"
                variant="outlined"
                color="primary"
                label={`${review?.revisions_applied} auto-revision${review?.revisions_applied === 1 ? "" : "s"}`}
              />
            )}
            <Chip
              size="small"
              variant="outlined"
              label={`Mode: ${reviewMode}`}
            />
          </Stack>

          <Stack direction="row" spacing={1}>
            {onRunReview && (
              <Button
                secondary
                size="small"
                disabled={isRunning}
                onClick={onRunReview}
              >
                {isRunning ? (
                  <CircularProgress size={14} color="inherit" />
                ) : (
                  "Run Agentic Review"
                )}
              </Button>
            )}
            {onAutoRevise && (
              <Button
                secondary
                size="small"
                disabled={isRunning}
                onClick={onAutoRevise}
              >
                Auto-Revise Draft
              </Button>
            )}
          </Stack>
        </Box>

        {review && meta && (
          <Alert severity={meta.severity}>
            <Typography variant="body2">{review.summary}</Typography>
            {review.agentic_error && (
              <Typography
                variant="caption"
                sx={{ display: "block", mt: 0.5, color: "text.secondary" }}
              >
                Agentic reviewer note: {review.agentic_error}
              </Typography>
            )}
          </Alert>
        )}

        {review && review.findings.length > 0 && (
          <Stack spacing={1}>
            {review.findings.map((finding, idx) => (
              <Box
                key={`${finding.category}-${idx}`}
                sx={{
                  p: 1,
                  borderRadius: 1,
                  bgcolor: "action.hover",
                }}
              >
                <Stack
                  direction="row"
                  spacing={0.75}
                  sx={{ alignItems: "center", flexWrap: "wrap", mb: 0.5 }}
                >
                  <Chip
                    size="small"
                    color={SEVERITY_COLOR[finding.severity]}
                    label={finding.severity.toUpperCase()}
                  />
                  <Chip
                    size="small"
                    variant="outlined"
                    label={finding.category.replace(/_/g, " ")}
                  />
                  {finding.source && (
                    <Chip
                      size="small"
                      variant="outlined"
                      label={finding.source}
                    />
                  )}
                  <Typography variant="subtitle2">{finding.claim}</Typography>
                </Stack>
                <Typography variant="body2" color="text.secondary">
                  {finding.evidence}
                </Typography>
                {finding.suggested_fix && (
                  <Typography
                    variant="caption"
                    sx={{ display: "block", mt: 0.5 }}
                  >
                    <strong>Suggested fix:</strong> {finding.suggested_fix}
                  </Typography>
                )}
              </Box>
            ))}
          </Stack>
        )}

        {reviewMode === "gate" &&
          hasBlockers &&
          onOverrideReviewChange &&
          onOverrideReasonChange && (
            <Box sx={{ pt: 0.5 }}>
              <FormControlLabel
                control={
                  <Checkbox
                    size="small"
                    checked={overrideReview}
                    onChange={(e) => onOverrideReviewChange(e.target.checked)}
                  />
                }
                label="Override blocking referee finding(s) with logged rationale"
              />
              {overrideReview && (
                <TextField
                  size="small"
                  fullWidth
                  label="Override rationale (required for audit log)"
                  placeholder="e.g., Confirmed super-Chandrasekhar SN Ia-CSM by spectroscopic team"
                  value={overrideReason}
                  onChange={(e) => onOverrideReasonChange(e.target.value)}
                />
              )}
              {reviewGate && !reviewGate.allowed && (
                <Typography
                  variant="caption"
                  color="error"
                  sx={{ display: "block", mt: 0.5 }}
                >
                  {reviewGate.reason}
                </Typography>
              )}
            </Box>
          )}
      </Stack>
    </Box>
  );
};

export default PublicationReviewPanel;
