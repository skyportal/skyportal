import { useEffect } from "react";

import Box from "@mui/material/Box";
import type { SxProps, Theme } from "@mui/material/styles";

import { FETCHED_TYPES, useFetchedCutouts } from "./ThumbnailList";
import { useGetProfileQuery } from "../../ducks/profile";

interface CutoutImageProps {
  thumbnail: any;
  alt: string;
  onFail: () => void;
  onLoad?: () => void;
  sx?: SxProps<Theme>;
}

const CutoutImage = ({
  thumbnail,
  alt,
  onFail,
  onLoad,
  sx,
}: CutoutImageProps) => {
  const invert = useGetProfileQuery().data?.preferences?.["invertThumbnails"];
  const fetched = useFetchedCutouts([thumbnail])[`${thumbnail.id}`];
  const failed = fetched !== undefined && !fetched.url;

  useEffect(() => {
    if (failed) onFail();
  }, [failed, onFail]);

  return (
    <Box
      component="img"
      src={
        FETCHED_TYPES.includes(thumbnail.type)
          ? fetched?.url
          : thumbnail.public_url
      }
      alt={alt}
      loading="lazy"
      onLoad={onLoad}
      onError={onFail}
      sx={{
        ...sx,
        filter: invert && thumbnail.is_grayscale ? "invert(1)" : "none",
      }}
    />
  );
};

export default CutoutImage;
