import Box from "@mui/material/Box";
import Skeleton from "@mui/material/Skeleton";

const LINE_COUNT = 42;
const SLIDER_COUNT = 5;

const SpectraPlotSkeleton = ({ height }: { height: string }) => (
  <Box sx={{ width: "100%" }}>
    <Skeleton variant="rounded" width="100%" height={height} />
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(5rem, auto))",
        gap: 1,
        padding: "0.5rem 1rem 0 1rem",
      }}
    >
      {[...Array(LINE_COUNT)].map((_, index) => (
        <Skeleton
          key={`line-${index}`}
          variant="rounded"
          width="4.5rem"
          height="1.4rem"
        />
      ))}
    </Box>
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(16rem, 1fr))",
        rowGap: 1,
        columnGap: 4,
        padding: "1rem 1rem 0 1rem",
      }}
    >
      {[...Array(SLIDER_COUNT)].map((_, index) => (
        <Skeleton key={`slider-${index}`} variant="rounded" height={64} />
      ))}
    </Box>
  </Box>
);

export default SpectraPlotSkeleton;
