import IconButton from "@mui/material/IconButton";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";

// The caret that opens and closes a section, turned up while open like an Accordion's.
const CollapseToggle = ({
  open,
  onToggle,
  label,
  testId,
}: {
  open: boolean;
  onToggle: () => void;
  label: string;
  testId?: string;
}) => (
  <IconButton
    size="small"
    onClick={(e) => {
      e.stopPropagation();
      onToggle();
    }}
    aria-expanded={open}
    aria-label={`${open ? "Collapse" : "Expand"} ${label}`}
    data-testid={testId}
    sx={{ ml: "auto" }}
  >
    <ExpandMoreIcon
      sx={{
        transform: open ? "rotate(180deg)" : "none",
        transition: "transform 0.2s",
      }}
    />
  </IconButton>
);

export default CollapseToggle;
