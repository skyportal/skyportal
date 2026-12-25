import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";

import Button from "../Button";

interface ValencyPublishSectionProps {
  hubToken: string;
  onHubTokenChange: (token: string) => void;
  directPublishEnabled: boolean;
  isRunning: boolean;
  onDryRun: () => void;
  onPublish: () => void;
  reviewUrl?: string | null | undefined;
  cliCommand?: string | null | undefined;
}

const ValencyPublishSection = ({
  hubToken,
  onHubTokenChange,
  directPublishEnabled,
  isRunning,
  onDryRun,
  onPublish,
  reviewUrl,
  cliCommand,
}: ValencyPublishSectionProps) => (
  <Stack spacing={1.5}>
    <Typography variant="subtitle2">Publish to Valency Hub</Typography>
    <TextField
      size="small"
      type="password"
      label="Valency Hub CLI Token (optional — never stored)"
      value={hubToken}
      onChange={(e) => onHubTokenChange(e.target.value)}
      fullWidth
    />
    <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
      <Button
        secondary
        disabled={isRunning || !directPublishEnabled}
        onClick={onDryRun}
      >
        Validate with Valency Hub (Dry Run)
      </Button>
      <Button
        primary
        disabled={isRunning || !directPublishEnabled}
        onClick={onPublish}
      >
        Submit Draft to Valency Hub
      </Button>
    </Box>
    {reviewUrl && (
      <Alert severity="success">
        Draft ready on Valency Hub:{" "}
        <Link href={reviewUrl} target="_blank" rel="noreferrer">
          Open review page <OpenInNewIcon fontSize="inherit" />
        </Link>
      </Alert>
    )}
    {cliCommand && (
      <Typography variant="caption" color="text.secondary">
        CLI command: <code>{cliCommand}</code>
      </Typography>
    )}
  </Stack>
);

export default ValencyPublishSection;
