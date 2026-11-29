import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MuiLink from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import HelpOutlineIcon from "@mui/icons-material/HelpOutlineOutlined";

interface AssociatedObj {
  obj_id: string;
  separation: number;
  survey?: string | null;
}

export const AssociatedObjChip = ({
  objId,
  survey,
  title,
}: {
  objId: string;
  survey?: string | null | undefined;
  title?: string;
}) => (
  <Tooltip title={title ?? objId}>
    <Chip
      size="small"
      variant="outlined"
      clickable
      component={Link}
      to={`/source/${objId}`}
      data-testid="associated-obj"
      label={
        <Box
          component="span"
          sx={{ display: "inline-flex", alignItems: "baseline", gap: 0.75 }}
        >
          {survey && (
            <Box
              component="span"
              sx={{
                fontSize: "0.65rem",
                fontWeight: 600,
                letterSpacing: "0.06em",
                textTransform: "uppercase",
                color: "text.secondary",
              }}
            >
              {survey}
            </Box>
          )}
          <Box
            component="span"
            sx={{
              fontWeight: 600,
              color: (theme) =>
                theme.palette.mode === "dark"
                  ? theme.palette.secondary.main
                  : theme.palette.primary.main,
            }}
          >
            {objId.length > 12 ? `${objId.slice(0, 8)}…` : objId}
          </Box>
        </Box>
      }
    />
  </Tooltip>
);

export const MatchingSourceHelp = ({
  objId,
  survey,
}: {
  objId: string;
  survey?: string | null | undefined;
}) => (
  <Tooltip
    title={
      <>
        <div>From a matching source</div>
        <div>
          {survey && <b>{survey} </b>}
          <MuiLink
            component={Link}
            to={`/source/${objId}`}
            color="inherit"
            underline="none"
            sx={{ fontWeight: 600 }}
          >
            {objId}
          </MuiLink>
        </div>
      </>
    }
  >
    <IconButton size="small" data-testid={`matchingSource_${objId}`}>
      <HelpOutlineIcon fontSize="small" />
    </IconButton>
  </Tooltip>
);

export const MatchingSourcesToggle = ({
  shown,
  onChange,
}: {
  shown: boolean;
  onChange: (shown: boolean) => void;
}) => (
  <FormControlLabel
    label={
      <Box
        component="span"
        sx={{ fontSize: "0.8rem", color: "text.secondary" }}
      >
        Matching sources
      </Box>
    }
    control={
      <Checkbox
        size="small"
        checked={shown}
        onChange={(event) => onChange(event.target.checked)}
      />
    }
    sx={{ m: 0, mr: 1 }}
  />
);

const AssociatedObjs = ({ objs }: { objs: AssociatedObj[] }) => (
  <>
    {objs.map((obj) => (
      <AssociatedObjChip
        key={obj.obj_id}
        objId={obj.obj_id}
        survey={obj.survey}
        title={`${obj.obj_id}, ${obj.separation.toFixed(2)}″ away`}
      />
    ))}
  </>
);

export default AssociatedObjs;
