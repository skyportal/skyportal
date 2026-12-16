import Box from "@mui/material/Box";
import Skeleton from "@mui/material/Skeleton";

const TAB_WIDTHS = ["2.5rem", "2.5rem", "3.5rem"];
const BAND_WIDTHS = ["2.5rem", "3rem", "3rem", "3rem"];
const CONTROL_ROWS = [
  { height: 33, widths: ["24rem", "11rem"] },
  { height: 24, widths: ["8rem", "10rem", "7rem", "8rem"] },
];
const DUPLICATES_ROW = { height: 32, widths: ["40rem"] };

interface PhotometryPlotSkeletonProps {
  height: string;
  showRunFit: boolean;
  showDuplicates: boolean;
}

const PhotometryPlotSkeleton = ({
  height,
  showRunFit,
  showDuplicates,
}: PhotometryPlotSkeletonProps) => (
  <Box sx={{ width: "100%" }}>
    <Box sx={{ display: "flex", gap: 3, paddingX: 2, paddingY: 1.5 }}>
      {TAB_WIDTHS.map((width, index) => (
        <Skeleton
          key={`tab-${index}`}
          variant="text"
          width={width}
          height={24}
        />
      ))}
    </Box>
    <Box sx={{ display: "flex", gap: 1, paddingX: 2, paddingTop: 1.5 }}>
      {BAND_WIDTHS.map((width, index) => (
        <Skeleton
          key={`band-${index}`}
          variant="rounded"
          width={width}
          height={28}
        />
      ))}
    </Box>
    <Skeleton variant="rounded" width="100%" height={height} />
    {showRunFit && (
      <Box sx={{ paddingX: 2, paddingY: "0.3rem" }}>
        <Skeleton variant="rounded" width="4.25rem" height={32} />
      </Box>
    )}
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: 1.5,
        marginX: 2,
        marginTop: 1,
        paddingX: 2,
        paddingY: 1.5,
      }}
    >
      {[...CONTROL_ROWS, ...(showDuplicates ? [DUPLICATES_ROW] : [])].map(
        ({ height: rowHeight, widths }, row) => (
          <Box
            key={`control-${row}`}
            sx={{ display: "flex", columnGap: 3, overflow: "hidden" }}
          >
            {widths.map((width, index) => (
              <Skeleton
                key={`control-${row}-${index}`}
                variant="rounded"
                width={width}
                height={rowHeight}
              />
            ))}
          </Box>
        ),
      )}
    </Box>
  </Box>
);

export default PhotometryPlotSkeleton;
