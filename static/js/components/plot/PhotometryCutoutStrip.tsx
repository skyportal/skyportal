import { ReactNode, useEffect, useState } from "react";

import CloseIcon from "@mui/icons-material/Close";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";

import { useGetProfileQuery } from "../../ducks/profile";
import { mjd_to_utc } from "../../units";
import { rgba } from "../../utils";
import useAlertCutouts from "../broker/useAlertCutouts";
import Button from "../Button";
import softButtonsSx from "../softButtons";
import { ControlsPanel } from "./PhotometryControls";

export interface CutoutPin {
  candid: string;
  photometryId: number | null;
  mjd: number | null;
  filter: string | null;
}

interface ResolvedAlert {
  candid: string;
  broker_id: number;
  survey: string | null;
}

const CUTOUTS = [
  { type: "new", label: "New" },
  { type: "ref", label: "Ref" },
  { type: "sub", label: "Sub" },
] as const;

const overlaySx = { position: "absolute", inset: 0, width: 1, height: 1 };

const CutoutMessage = ({ children }: { children: ReactNode }) => (
  <Box
    sx={{
      aspectRatio: "3 / 1",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      textAlign: "center",
      px: 2,
      bgcolor: "action.hover",
      color: "text.secondary",
      fontSize: "0.8rem",
    }}
  >
    {children}
  </Box>
);

const CutoutsLoading = () => (
  <Skeleton
    variant="rectangular"
    sx={{ height: "auto", aspectRatio: "3 / 1" }}
  />
);

const CutoutImages = ({ alert }: { alert: ResolvedAlert }) => {
  const invert = useGetProfileQuery().data?.preferences?.["invertThumbnails"];
  const { cutouts, error } = useAlertCutouts(
    alert.broker_id,
    alert.candid,
    alert.survey ?? "ZTF",
  );

  if (error) return <CutoutMessage>{error}</CutoutMessage>;
  if (!cutouts) return <CutoutsLoading />;

  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "repeat(3, 1fr)",
        gap: "2px",
      }}
    >
      {CUTOUTS.map(({ type, label }) => (
        <Box
          key={type}
          sx={{
            position: "relative",
            aspectRatio: "1 / 1",
            bgcolor: "action.hover",
          }}
        >
          {cutouts[type] && (
            <>
              <Box
                component="img"
                src={cutouts[type]}
                alt={label}
                sx={{
                  ...overlaySx,
                  imageRendering: "pixelated",
                  filter: invert ? "invert(1)" : "none",
                }}
              />
              <Box
                component="img"
                src="/static/images/crosshairs.png"
                alt=""
                sx={overlaySx}
              />
            </>
          )}
          <Box
            component="span"
            sx={{
              position: "absolute",
              left: "0.3rem",
              bottom: "0.3rem",
              px: "0.35em",
              borderRadius: "0.2rem",
              bgcolor: "rgba(0, 0, 0, 0.55)",
              color: "white",
              fontSize: "0.7rem",
              lineHeight: 1.5,
            }}
          >
            {label}
          </Box>
        </Box>
      ))}
    </Box>
  );
};

/** One pinned epoch: resolves its alert, then shows that alert's cutouts. */
const PinnedCutout = ({
  pin,
  color,
  onRemove,
}: {
  pin: CutoutPin;
  color: string;
  onRemove: () => void;
}) => {
  const [alert, setAlert] = useState<ResolvedAlert | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setAlert(null);
    setError(null);

    // A point the broker served that was never saved has no row to look up, so
    // it is resolved by the alert id it arrived carrying.
    const lookup =
      pin.photometryId != null
        ? `/api/brokers/photometry/${pin.photometryId}/alert`
        : `/api/brokers/photometry/alert?candid=${encodeURIComponent(pin.candid)}`;

    fetch(lookup, { headers: { "Content-Type": "application/json" } })
      .then((response) => response.json())
      .then((payload) => {
        if (!alive) return;
        if (payload?.status === "success") {
          setAlert(payload.data);
        } else {
          setError(payload?.message ?? "No cutouts for this point.");
        }
      })
      .catch(() => alive && setError("Could not reach the server."));

    return () => {
      alive = false;
    };
  }, [pin.candid, pin.photometryId]);

  return (
    <Box
      sx={{
        border: 1,
        borderColor: "divider",
        borderRadius: 2,
        overflow: "hidden",
        bgcolor: "background.paper",
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 1,
          pl: 1.25,
          pr: 0.5,
          py: 0.5,
        }}
      >
        <Box
          sx={{
            width: 10,
            height: 10,
            flexShrink: 0,
            borderRadius: "50%",
            bgcolor: color,
          }}
        />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography
            noWrap
            sx={{ fontSize: "0.8rem", fontWeight: 600, lineHeight: 1.4 }}
          >
            {pin.mjd != null
              ? `${mjd_to_utc(pin.mjd).replace("T", " ").slice(0, 16)} UTC`
              : "Unknown date"}
          </Typography>
          <Typography
            noWrap
            sx={{
              fontSize: "0.7rem",
              color: "text.secondary",
              lineHeight: 1.4,
            }}
          >
            {[pin.filter, pin.mjd != null && `MJD ${pin.mjd.toFixed(4)}`]
              .filter(Boolean)
              .join(" · ")}
          </Typography>
        </Box>
        <IconButton
          size="small"
          onClick={onRemove}
          aria-label="Remove this epoch"
        >
          <CloseIcon sx={{ fontSize: "1rem" }} />
        </IconButton>
      </Box>
      {error ? (
        <CutoutMessage>{error}</CutoutMessage>
      ) : alert ? (
        <CutoutImages alert={alert} />
      ) : (
        <CutoutsLoading />
      )}
    </Box>
  );
};

interface PhotometryCutoutStripProps {
  pins: CutoutPin[];
  filterColors: Record<string, number[]> | null;
  onRemove: (candid: string) => void;
  onClear: () => void;
}

/**
 * The images behind the points someone clicked, kept side by side.
 *
 * Pinned rather than shown one at a time: deciding whether an outburst is real
 * means comparing epochs against each other, which a view that replaces itself
 * on every click cannot do.
 */
const PhotometryCutoutStrip = ({
  pins,
  filterColors,
  onRemove,
  onClear,
}: PhotometryCutoutStripProps) => {
  if (pins.length === 0) return null;

  return (
    <ControlsPanel>
      <Box
        sx={(theme) => ({
          ...softButtonsSx(theme),
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        })}
      >
        <Typography sx={{ fontSize: "0.875rem", fontWeight: 600 }}>
          Cutouts ({pins.length})
        </Typography>
        <Button size="small" color="grey" onClick={onClear}>
          Clear
        </Button>
      </Box>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns:
            "repeat(auto-fill, minmax(min(18rem, 100%), 1fr))",
          gap: 1.5,
        }}
      >
        {[...pins]
          .sort((a, b) => (a.mjd ?? 0) - (b.mjd ?? 0))
          .map((pin) => (
            <PinnedCutout
              key={pin.candid}
              pin={pin}
              color={rgba(filterColors?.[pin.filter ?? ""] ?? [0, 0, 0], 1)}
              onRemove={() => onRemove(pin.candid)}
            />
          ))}
      </Box>
    </ControlsPanel>
  );
};

export default PhotometryCutoutStrip;
