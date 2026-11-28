import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";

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
