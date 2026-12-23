import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Skeleton from "@mui/material/Skeleton";

import ThumbnailList from "../thumbnail/ThumbnailList";

import useAlertCutouts from "./useAlertCutouts";

export const CutoutsSkeleton = ({ size }: { size: string }) => (
  <Box sx={{ display: "flex", gap: 0.5 }}>
    {["new", "ref", "sub"].map((type) => (
      <Skeleton key={type} variant="rounded" width={size} height={size} />
    ))}
  </Box>
);

interface CutoutTripletProps {
  brokerId: number;
  candid: string | number;
  survey: string;
  ra: number;
  dec: number;
  size?: string;
}

/**
 * Fetch an alert's science/template/difference cutouts from the broker API and
 * render them (client-side FITS -> image, borrowed from fritz) via the core
 * ThumbnailList.
 */
const CutoutTriplet = ({
  brokerId,
  candid,
  survey,
  ra,
  dec,
  size = "5rem",
}: CutoutTripletProps) => {
  const { cutouts, error } = useAlertCutouts(brokerId, candid, survey);

  if (error)
    return (
      <Alert
        severity="info"
        icon={false}
        sx={{
          fontSize: "0.65rem",
          padding: "0 0.5rem",
          maxWidth: `calc(3 * ${size})`,
        }}
      >
        {error}
      </Alert>
    );
  if (cutouts === null) return <CutoutsSkeleton size={size} />;

  return (
    <ThumbnailList
      thumbnails={[
        { type: "new", id: 0, public_url: cutouts.new },
        { type: "ref", id: 1, public_url: cutouts.ref },
        { type: "sub", id: 2, public_url: cutouts.sub },
      ]}
      ra={ra}
      dec={dec}
      displayTypes={["new", "ref", "sub"]}
      // Compact triplet for the alert card: the default (13rem, for the source
      // page) is too large here and the three cutouts overlap.
      size={size}
      titleSize="0.7rem"
      noMargin
    />
  );
};

export default CutoutTriplet;
