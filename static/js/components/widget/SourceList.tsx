import { ReactNode, useState } from "react";
import { Link } from "react-router-dom";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import MuiLink from "@mui/material/Link";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";
import { alpha, lighten } from "@mui/material/styles";
import ImageNotSupportedOutlined from "@mui/icons-material/ImageNotSupportedOutlined";

import DynamicTagDisplay from "./DynamicTagDisplay";
import { muted } from "./WidgetCard";
import ExpandableCell from "../ExpandableCell";
import CutoutImage from "../thumbnail/CutoutImage";
import {
  FETCHED_TYPES,
  isPlaceholder,
  twoMassUrl,
} from "../thumbnail/ThumbnailList";
import { dec_to_dms, ra_to_hours } from "../../units";

const STAMP_SIZE = "5rem";

const latestClassification = (source: any) => {
  const classifications = source.classifications ?? [];
  let candidates = classifications.filter(
    (c: any) => c.probability > 0 && c.ml === false,
  );
  if (candidates.length === 0) {
    candidates = classifications.filter((c: any) => c.probability > 0);
  }
  const [latest] = [...candidates].sort((a: any, b: any) =>
    a.modified < b.modified ? 1 : -1,
  );
  return latest?.classification ?? null;
};

const tnsUrl = (tnsName: string) =>
  `https://www.wis-tns.org/object/${
    tnsName.trim().includes(" ") ? tnsName.split(" ")[1] : tnsName
  }`;

const SourceStamp = ({ source }: { source: any }) => {
  const [failed, setFailed] = useState(0);
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  const thumbnails = (source.thumbnails ?? []).filter(
    (t: any) => !isPlaceholder(t.public_url),
  );
  if (thumbnails.some((t: any) => FETCHED_TYPES.includes(t.type))) {
    thumbnails.push({
      type: "2mass",
      public_url: twoMassUrl(source.ra, source.dec),
    });
  }
  const thumbnail = thumbnails[failed];
  const loaded = thumbnail && loadedSrc === thumbnail.public_url;

  return (
    <Box
      component={Link}
      to={`/source/${source.obj_id}`}
      sx={{
        position: "relative",
        flexShrink: 0,
        width: STAMP_SIZE,
        height: STAMP_SIZE,
        borderRadius: 2,
        overflow: "hidden",
        bgcolor: muted(0.06),
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      {thumbnail ? (
        <>
          <CutoutImage
            key={thumbnail.public_url}
            thumbnail={thumbnail}
            alt={source.obj_id}
            onLoad={() => setLoadedSrc(thumbnail.public_url)}
            onFail={() => setFailed(failed + 1)}
            sx={{
              width: "100%",
              height: "100%",
              display: "block",
              opacity: loaded ? 1 : 0,
              transition: "opacity 0.3s",
            }}
          />
          {!loaded && (
            <Skeleton
              variant="rectangular"
              sx={{ position: "absolute", inset: 0, height: "100%" }}
            />
          )}
        </>
      ) : (
        <ImageNotSupportedOutlined
          fontSize="small"
          sx={{ color: muted(0.3) }}
        />
      )}
    </Box>
  );
};

export const SourceListSkeleton = () => (
  <Box sx={{ overflow: "hidden" }}>
    {[...Array(4)].map((_, index) => (
      <Box key={index} sx={{ display: "flex", gap: 1.5, py: 1 }}>
        <Skeleton
          variant="rounded"
          width={STAMP_SIZE}
          height={STAMP_SIZE}
          sx={{ borderRadius: 2 }}
        />
        <Box sx={{ flex: 1 }}>
          <Skeleton variant="text" width="50%" height={22} />
          <Skeleton variant="text" width="30%" />
          <Skeleton variant="text" width="60%" />
        </Box>
      </Box>
    ))}
  </Box>
);

interface SourceRowProps {
  source: any;
  testId: string;
  meta: ReactNode;
  displayTNS?: boolean;
  showGroups?: boolean;
}

const pillSx = {
  px: 0.75,
  py: 0.125,
  borderRadius: 1,
  fontSize: "0.72rem",
  fontWeight: 600,
  lineHeight: 1.5,
  whiteSpace: "nowrap",
} as const;

export const ClassificationPill = ({ children }: { children: ReactNode }) => (
  <Box
    component="span"
    sx={(theme) => ({
      ...pillSx,
      color:
        theme.palette.mode === "dark"
          ? lighten(theme.palette.primary.main, 0.5)
          : theme.palette.primary.main,
      bgcolor: alpha(theme.palette.primary.main, 0.12),
    })}
  >
    {children}
  </Box>
);

export const SourceRow = ({
  source,
  testId,
  meta,
  displayTNS = true,
  showGroups = false,
}: SourceRowProps) => {
  const classification = latestClassification(source);
  const tnsName = displayTNS && source.tns_name?.length > 0 && source.tns_name;
  const groups: any[] = (showGroups && source.groups) || [];

  return (
    <Box
      data-testid={testId}
      sx={{
        display: "flex",
        gap: 1.5,
        py: 1.25,
        "& + &": { borderTop: 1, borderColor: "divider" },
      }}
    >
      <SourceStamp source={source} />
      <Box
        sx={{
          flex: 1,
          minWidth: 0,
          display: "flex",
          flexDirection: "column",
          gap: 0.5,
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.75 }}>
          <MuiLink
            component={Link}
            to={`/source/${source.obj_id}`}
            noWrap
            sx={{ minWidth: 0, fontWeight: 600 }}
          >
            <span>{source.obj_id}</span>
          </MuiLink>
          {tnsName && (
            <MuiLink
              href={tnsUrl(tnsName)}
              target="_blank"
              rel="noreferrer"
              underline="none"
              sx={{
                ...pillSx,
                ...(tnsName.includes("SN")
                  ? { bgcolor: "primary.main", color: "primary.contrastText" }
                  : { bgcolor: muted(0.08), color: "text.primary" }),
              }}
            >
              {tnsName}
            </MuiLink>
          )}
          <Typography
            component="span"
            variant="caption"
            sx={{
              ml: "auto",
              flexShrink: 0,
              whiteSpace: "nowrap",
              color: muted(0.5),
            }}
          >
            {meta}
          </Typography>
        </Box>
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            columnGap: 1.25,
            rowGap: 0.5,
          }}
        >
          {classification && (
            <ClassificationPill>{classification}</ClassificationPill>
          )}
          <Typography
            variant="caption"
            sx={{
              display: "flex",
              columnGap: 1.25,
              fontVariantNumeric: "tabular-nums",
              whiteSpace: "nowrap",
            }}
          >
            {[
              ["α", ra_to_hours(source.ra)],
              ["δ", dec_to_dms(source.dec)],
            ].map(([label, value]) => (
              <span key={label}>
                <Box component="span" sx={{ color: muted(0.4), mr: 0.5 }}>
                  {label}
                </Box>
                {value}
              </span>
            ))}
          </Typography>
        </Box>
        {groups.length > 0 && (
          <ExpandableCell
            maxVisible={2}
            items={groups.map((group) => (
              <Chip
                key={group.id}
                label={group.name}
                size="small"
                variant="outlined"
                component={Link}
                to={`/group/${group.id}`}
                clickable
                sx={{ height: 20, maxWidth: "10rem", fontSize: "0.7rem" }}
              />
            ))}
          />
        )}
        <DynamicTagDisplay source={source} />
      </Box>
    </Box>
  );
};
