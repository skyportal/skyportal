import { ReactNode, useEffect, useRef, useState } from "react";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import CheckIcon from "@mui/icons-material/Check";
import ContentCopyIcon from "@mui/icons-material/ContentCopy";
import UpdateSourceCoordinates from "./UpdateSourceCoordinates";
import { useIsReadOnly } from "../../ducks/profile";
import { dec_to_dms, ra_to_hours } from "../../units";
import { Source } from "../../types";

const CoordLabel = ({ children }: { children: ReactNode }) => (
  <Box component="span" sx={{ color: "text.disabled", mr: 0.5 }}>
    {children}
  </Box>
);

const CopyCoordButton = ({
  text,
  label,
  testId,
}: {
  text: string;
  label: string;
  testId: string;
}) => {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
    },
    [],
  );

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(text);
      setCopied(true);
      if (timerRef.current) {
        clearTimeout(timerRef.current);
      }
      timerRef.current = setTimeout(() => setCopied(false), 1500);
    } catch {
      // ignore clipboard failures in restricted contexts
    }
  };

  return (
    <Tooltip title={copied ? "Copied" : label} placement="top">
      <IconButton
        size="small"
        aria-label={label}
        data-testid={testId}
        onClick={handleCopy}
        sx={{
          p: "2px",
          ml: 0.25,
          color: copied ? "success.main" : "text.secondary",
          opacity: copied ? 1 : 0.6,
          "&:hover, &:focus-visible": {
            opacity: 1,
            color: copied ? "success.main" : "text.primary",
          },
          "& .MuiSvgIcon-root": { fontSize: "0.75rem" },
        }}
      >
        {copied ? <CheckIcon /> : <ContentCopyIcon />}
      </IconButton>
    </Tooltip>
  );
};

interface SourceCoordinatesProps {
  source: Source & {
    adjusted_position?: {
      ra?: number;
      dec?: number;
      gal_lat?: number;
      gal_lon?: number;
      ebv?: number;
      separation?: number;
    };
    ebv?: number;
  };
  showExtinction?: boolean;
}

const SourceCoordinates = ({
  source,
  showExtinction = true,
}: SourceCoordinatesProps) => {
  const isReadOnly = useIsReadOnly();
  const ra = source?.adjusted_position?.ra ?? source.ra;
  const dec = source?.adjusted_position?.dec ?? source.dec;
  const gal_lon = source?.adjusted_position?.gal_lon ?? source.gal_lon;
  const gal_lat = source?.adjusted_position?.gal_lat ?? source.gal_lat;
  const ebv = source?.adjusted_position?.ebv ?? source.ebv;
  const sexagesimal = `${ra_to_hours(ra, ":")} ${dec_to_dms(dec, ":")}`;
  const decimal = `${ra.toFixed(6)}, ${dec.toFixed(6)}`;

  const title =
    (source?.adjusted_position?.separation ?? 0) > 0
      ? `The coordinates displayed here have been re-computed using the object's photometry (${source.adjusted_position!.separation!.toFixed(
          2,
        )}" from the original)`
      : "";

  return (
    <Tooltip title={title} placement="top">
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          columnGap: 1.5,
          rowGap: 0.25,
          mb: 0.25,
          fontVariantNumeric: "tabular-nums",
          "& .edit-position": {
            opacity: 0,
            transition: "opacity 0.15s",
            "& .MuiIconButton-root": { p: "1px", color: "text.secondary" },
            "& .MuiSvgIcon-root": { fontSize: "0.75rem" },
          },
          "&:hover .edit-position, &:focus-within .edit-position": {
            opacity: 1,
          },
          "@media (hover: none)": { "& .edit-position": { opacity: 1 } },
        }}
      >
        <Box
          component="span"
          sx={{
            display: "inline-flex",
            alignItems: "center",
            fontWeight: 500,
          }}
        >
          {sexagesimal}
          <CopyCoordButton
            text={sexagesimal}
            label="Copy sexagesimal coordinates"
            testId="copy-sexagesimal-coords"
          />
        </Box>
        <Box
          component="span"
          sx={{ display: "inline-flex", alignItems: "center" }}
        >
          <CoordLabel>&alpha;, &delta;</CoordLabel>
          {decimal}
          <CopyCoordButton
            text={decimal}
            label="Copy decimal coordinates"
            testId="copy-decimal-coords"
          />
        </Box>
        <span>
          <CoordLabel>
            <i>l</i>, <i>b</i>
          </CoordLabel>
          {gal_lon?.toFixed(6)}, {gal_lat?.toFixed(6)}
        </span>
        <Box
          component="span"
          sx={{ display: "inline-flex", alignItems: "center" }}
        >
          {showExtinction && ebv != null && (
            <>
              <CoordLabel>E(B-V)</CoordLabel>
              {ebv.toFixed(2)}
            </>
          )}
          {!isReadOnly && (
            <span className="edit-position">
              <UpdateSourceCoordinates source={source} />
            </span>
          )}
        </Box>
      </Box>
    </Tooltip>
  );
};

export default SourceCoordinates;
