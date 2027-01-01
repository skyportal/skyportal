import { type ReactNode, useState } from "react";
import Link from "@mui/material/Link";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Popover from "@mui/material/Popover";
import Tooltip from "@mui/material/Tooltip";
import { alpha } from "@mui/material/styles";
import type { BrokerHost } from "../../ducks/brokers";
import { REDSHIFT_TYPES } from "../source/SourceRedshift";
import softButtonsSx from "../softButtons";
import { dec_to_dms, ra_to_hours } from "../../units";

export const zDigits = (zErr: number | null | undefined) =>
  zErr ? Math.min(6, Math.max(1, Math.ceil(Math.abs(Math.log10(zErr))))) : 4;

export const hostUrl = ({
  catalog,
  objname,
  ra,
  dec,
}: {
  catalog?: string | null | undefined;
  objname?: string | null;
  ra?: number | null;
  dec?: number | null;
}) => {
  if (catalog === "NED" && objname) {
    return `https://ned.ipac.caltech.edu/byname?objname=${encodeURIComponent(
      objname,
    )}`;
  }
  if (ra == null || dec == null) return null;
  const layer = catalog === "LSDR9" ? "ls-dr9" : "ls-dr10";
  return `https://www.legacysurvey.org/viewer?ra=${ra}&dec=${dec}&layer=${layer}&zoom=16&mark=${ra},${dec}`;
};

const formatZ = (
  z: number,
  zErr: number | null | undefined,
  zType: string | null | undefined,
) => {
  const digits = zDigits(zErr);
  const type = REDSHIFT_TYPES.find(({ value }) => value === zType)?.label;
  return [
    `${z.toFixed(digits)}${zErr != null ? ` ± ${zErr.toFixed(digits)}` : ""}`,
    type,
  ]
    .filter(Boolean)
    .join(" · ");
};

const formatSeparation = (
  arcsec: number | null | undefined,
  kpc: number | null | undefined,
) => {
  if (arcsec == null) return null;
  return `${arcsec.toFixed(2)}″${kpc != null ? ` (${kpc.toFixed(1)} kpc)` : ""}`;
};

export interface HostSummary {
  name: string;
  tag?: string | undefined;
  heading?: string | undefined;
  primary?: boolean | undefined;
  suggested?: boolean | undefined;
  extraRows?: [string, string][] | undefined;
  ra?: number | null | undefined;
  dec?: number | null | undefined;
  z?: number | null | undefined;
  zErr?: number | null | undefined;
  zType?: string | null | undefined;
  sepArcsec?: number | null | undefined;
  sepKpc?: number | null | undefined;
  distMpc?: number | null | undefined;
  catalog?: string | null | undefined;
  dDlr?: number | null | undefined;
  url?: string | null | undefined;
}

const detailRows = (host: HostSummary): [string, string][] => {
  const { ra, dec } = host;
  const hasPosition = ra != null && dec != null;
  const rows: [string, string | null | undefined][] = [
    ["Catalog", host.catalog],
    [
      "Position",
      hasPosition ? `${ra_to_hours(ra, ":")} ${dec_to_dms(dec, ":")}` : null,
    ],
    ["α, δ", hasPosition ? `${ra.toFixed(6)}, ${dec.toFixed(6)}` : null],
    [
      "Redshift",
      host.z != null ? formatZ(host.z, host.zErr, host.zType) : null,
    ],
    [
      "Distance",
      host.distMpc != null ? `${host.distMpc.toFixed(1)} Mpc` : null,
    ],
    ["Separation", formatSeparation(host.sepArcsec, host.sepKpc)],
    ["d_DLR", host.dDlr != null ? host.dDlr.toFixed(2) : null],
    ...(host.extraRows ?? []),
  ];
  return rows.filter((row): row is [string, string] => row[1] != null);
};

export const HostChip = ({
  host,
  onDelete,
  popoverAction,
  testId,
}: {
  host: HostSummary;
  onDelete?: (() => void) | undefined;
  popoverAction?: ((close: () => void) => ReactNode) | undefined;
  testId?: string | undefined;
}) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const closePopover = () => setAnchor(null);
  const action = popoverAction?.(closePopover);
  const heading = host.heading ?? host.tag;
  const meta = [
    host.z != null ? `z ${host.z.toFixed(zDigits(host.zErr))}` : null,
    host.sepArcsec != null ? `${host.sepArcsec.toFixed(1)}″` : null,
    host.sepKpc != null ? `${host.sepKpc.toFixed(1)} kpc` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <>
      <Tooltip title={anchor ? "" : "Click for host details"}>
        <Chip
          size="small"
          data-testid={testId}
          variant={host.primary ? "filled" : "outlined"}
          onClick={(e) => setAnchor(e.currentTarget)}
          onDelete={onDelete}
          sx={
            host.primary
              ? (theme) => {
                  const { main } = theme.palette.success;
                  return {
                    bgcolor: alpha(main, 0.16),
                    color: "text.primary",
                    "&:hover": { bgcolor: alpha(main, 0.24) },
                    "& .MuiChip-deleteIcon": {
                      color: alpha(main, 0.45),
                      "&:hover": { color: main },
                    },
                  };
                }
              : host.suggested
                ? (theme) => {
                    const { main } = theme.palette.success;
                    return {
                      borderStyle: "dashed",
                      borderColor: alpha(main, 0.6),
                      bgcolor: alpha(main, 0.06),
                      color: "text.primary",
                      "&:hover": { bgcolor: alpha(main, 0.14) },
                    };
                  }
                : (theme) => ({
                    bgcolor:
                      theme.palette.mode === "light"
                        ? "common.white"
                        : "background.paper",
                  })
          }
          label={
            <Box
              component="span"
              sx={{ display: "inline-flex", alignItems: "baseline", gap: 0.75 }}
            >
              {host.tag && (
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
                  {host.tag}
                </Box>
              )}
              <Box component="span" sx={{ fontWeight: 600 }}>
                {host.name}
              </Box>
              {meta && (
                <Box
                  component="span"
                  sx={{
                    color: "text.secondary",
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {meta}
                </Box>
              )}
            </Box>
          }
        />
      </Tooltip>
      <Popover
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={closePopover}
        anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
        transformOrigin={{ vertical: -6, horizontal: "left" }}
        slotProps={{
          paper: {
            sx: (theme) => ({
              borderRadius: 3,
              border: 1,
              borderColor: "divider",
              bgcolor:
                theme.palette.mode === "light"
                  ? "common.white"
                  : "background.paper",
              ...softButtonsSx(theme),
            }),
          },
        }}
      >
        <Box sx={{ p: 1.5, minWidth: 200, fontSize: "0.85rem" }}>
          {heading && (
            <Box
              sx={{
                fontSize: "0.65rem",
                fontWeight: 600,
                letterSpacing: "0.06em",
                textTransform: "uppercase",
                color: "text.secondary",
              }}
            >
              {heading}
            </Box>
          )}
          <Box sx={{ fontWeight: 600, fontSize: "0.95rem", mb: 1 }}>
            {host.url ? (
              <Link
                href={host.url}
                target="_blank"
                rel="noopener noreferrer"
                underline="hover"
              >
                {host.name}
              </Link>
            ) : (
              host.name
            )}
          </Box>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: "auto 1fr",
              columnGap: 2,
              rowGap: 0.5,
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {detailRows(host).map(([label, value]) => (
              <Box key={label} sx={{ display: "contents" }}>
                <Box sx={{ color: "text.secondary" }}>{label}</Box>
                <Box>{value}</Box>
              </Box>
            ))}
          </Box>
          {action && (
            <Box
              sx={{
                mt: 1.5,
                pt: 1.25,
                borderTop: 1,
                borderColor: "divider",
              }}
            >
              {action}
            </Box>
          )}
        </Box>
      </Popover>
    </>
  );
};

export const brokerHostSummary = (
  host: BrokerHost,
  tag?: string,
): HostSummary => ({
  name: host.objname || host.catalog || "Host",
  tag,
  z: host.z,
  zErr: host.z_err,
  zType: host.z_type,
  sepArcsec: host.sep_arcsec,
  sepKpc: host.sep_kpc,
  distMpc: host.dist_mpc,
  catalog: host.catalog,
  dDlr: host.d_dlr,
  ra: host.ra,
  dec: host.dec,
  url: hostUrl(host),
});

const BrokerHostChip = ({ host }: { host: BrokerHost | undefined }) => {
  if (!host) {
    return (
      <Box component="span" sx={{ color: "text.secondary" }}>
        None
      </Box>
    );
  }
  return <HostChip host={brokerHostSummary(host)} />;
};

export default BrokerHostChip;
