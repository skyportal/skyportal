import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";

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

const AssociatedObjs = ({ objs }: { objs: LinkedObj[] }) => (
  <>
    {objs.map((obj) => (
      <LinkedObjChip key={obj.obj_id} obj={obj} testId="associated-obj" />
    ))}
  </>
);

export default AssociatedObjs;
