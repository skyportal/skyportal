import { Link } from "react-router-dom";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MuiLink from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import LinkIcon from "@mui/icons-material/Link";
import { alpha, Theme } from "@mui/material/styles";

interface LinkedObj {
  obj_id: string;
  separation: number;
  survey?: string | null;
}

export const LinkedObjChip = ({
  obj,
  testId,
  action,
}: {
  obj: LinkedObj;
  testId: string;
  action?: React.ReactNode;
}) => (
  <Tooltip
    title={
      <Box
        sx={{
          display: "flex",
          flexDirection: "column",
          alignItems: "flex-start",
          gap: 0.5,
        }}
      >
        {`${obj.obj_id}, ${obj.separation.toFixed(2)}″ away`}
        {action}
      </Box>
    }
  >
    <Chip
      size="small"
      variant="outlined"
      clickable
      component={Link}
      to={`/source/${obj.obj_id}`}
      data-testid={testId}
      label={
        <Box
          component="span"
          sx={{ display: "inline-flex", alignItems: "baseline", gap: 0.75 }}
        >
          {obj.survey && (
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
              {obj.survey}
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
            {obj.obj_id.length > 12 ? `${obj.obj_id.slice(0, 8)}…` : obj.obj_id}
          </Box>
        </Box>
      }
    />
  </Tooltip>
);

export const MatchingSourceLink = ({
  objId,
  survey,
}: {
  objId: string;
  survey?: string | null | undefined;
}) => (
  <Tooltip
    placement="right"
    title={
      <>
        <div>{`From a ${survey ? `${survey} ` : ""}matching source`}</div>
        <Box component="span" sx={{ fontWeight: 600 }}>
          {objId}
        </Box>
      </>
    }
  >
    <IconButton
      size="small"
      color="warning"
      component={Link}
      to={`/source/${objId}`}
      data-testid={`matchingSource_${objId}`}
    >
      <LinkIcon fontSize="small" />
    </IconButton>
  </Tooltip>
);

export const MatchingSourceWarning = ({
  matches,
}: {
  matches: {
    id: number;
    obj_id: string;
    survey?: string | null;
    text: string;
  }[];
}) =>
  matches.length ? (
    <Alert severity="warning" data-testid="matchingSourceWarning">
      {matches.map((match) => (
        <div key={match.id}>
          <MuiLink
            component={Link}
            to={`/source/${match.obj_id}`}
            color="inherit"
            underline="none"
            sx={{ fontWeight: 600 }}
          >
            {match.obj_id}
          </MuiLink>
          {` (${match.survey ? `${match.survey} ` : ""}matching source) ${match.text}`}
        </div>
      ))}
    </Alert>
  ) : null;

export const MATCHING_ROW_CLASS = "matching-source-row";

export const matchingTableSx = (theme: Theme) => ({
  "& .MuiDataGrid-cell a:not(.MuiLink-root):not(.MuiButtonBase-root)": {
    color: "inherit",
    fontWeight: "inherit",
    transition: theme.transitions.create("color", {
      duration: theme.transitions.duration.short,
    }),
    "&:hover": {
      color:
        theme.palette.mode === "dark"
          ? theme.palette.secondary.main
          : theme.palette.primary.main,
    },
  },
  "& .MuiDataGrid-cell[data-field='instrument'] a:not(.MuiLink-root):not(.MuiButtonBase-root)":
    { fontWeight: 600 },
  [`& .${MATCHING_ROW_CLASS}`]: {
    backgroundColor: alpha(theme.palette.warning.main, 0.08),
    "&:hover": { backgroundColor: alpha(theme.palette.warning.main, 0.14) },
  },
  "& .MuiDataGrid-row--dynamicHeight > .MuiDataGrid-cell": {
    whiteSpace: "nowrap",
    overflow: "hidden",
    textOverflow: "ellipsis",
  },
});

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

const AssociatedObjs = ({ objs }: { objs: LinkedObj[] }) => (
  <>
    {objs.map((obj) => (
      <LinkedObjChip key={obj.obj_id} obj={obj} testId="associated-obj" />
    ))}
  </>
);

export default AssociatedObjs;
