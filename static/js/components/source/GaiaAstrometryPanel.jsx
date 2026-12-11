import React from "react";
import { skyportalApi } from "../../api/skyportalApi";
import PropTypes from "prop-types";
import Grid from "@mui/material/Grid";
import Typography from "@mui/material/Typography";
import CircularProgress from "@mui/material/CircularProgress";
import Accordion from "@mui/material/Accordion";
import AccordionSummary from "@mui/material/AccordionSummary";
import AccordionDetails from "@mui/material/AccordionDetails";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import Paper from "@mui/material/Paper";
import Link from "@mui/material/Link";

function formatValue(value, digits = 3) {
  if (value == null || Number.isNaN(value)) {
    return "N/A";
  }
  return Number(value).toFixed(digits);
}

function pad(value) {
  return String(value).padStart(2, "0");
}

function formatRightAscension(degrees) {
  if (degrees == null || Number.isNaN(Number(degrees))) return "N/A";
  const totalSeconds = ((Number(degrees) / 15) * 3600 + 86400) % 86400;
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return `${pad(hours)}:${pad(minutes)}:${seconds.toFixed(2).padStart(5, "0")}`;
}

function formatDeclination(degrees) {
  if (degrees == null || Number.isNaN(Number(degrees))) return "N/A";
  const sign = Number(degrees) < 0 ? "-" : "+";
  const totalSeconds = Math.abs(Number(degrees)) * 3600;
  const wholeDegrees = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  return `${sign}${pad(wholeDegrees)}:${pad(minutes)}:${seconds.toFixed(2).padStart(5, "0")}`;
}

function SummaryCard({ label, value }) {
  return (
    <Paper
      variant="outlined"
      sx={{
        p: 1.25,
        minHeight: "4.5rem",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
      }}
    >
      <Typography variant="caption" color="text.secondary">
        {label}
      </Typography>
      <Typography variant="body1" sx={{ fontWeight: 600 }}>
        {value}
      </Typography>
    </Paper>
  );
}

SummaryCard.propTypes = {
  label: PropTypes.string.isRequired,
  value: PropTypes.string.isRequired,
};

const gaiaApi = skyportalApi.injectEndpoints({
  endpoints: (build) => ({
    getSourceGaiaAstrometry: build.query({
      query: (id) => `api/sources/${encodeURIComponent(id)}/gaia_astrometry`,
    }),
  }),
});

export default function GaiaAstrometryPanel({ sourceId, storedGaiaId }) {
  const [expanded, setExpanded] = React.useState(false);
  const { data, isFetching, isError } = gaiaApi.useGetSourceGaiaAstrometryQuery(
    sourceId,
    {
      skip: !expanded,
    },
  );
  const astrometry = data?.astrometry
    ? { ...data.astrometry, match_radius_arcsec: data.match_radius_arcsec }
    : null;
  const status = isFetching
    ? "loading"
    : isError
      ? "error"
      : astrometry
        ? "ready"
        : "empty";
  const errorMessage = "Unable to retrieve Gaia astrometry.";
  const resolvedGaiaDr3Value = data?.gaia_dr3_id;

  return (
    <Accordion
      expanded={expanded}
      onChange={(_, open) => setExpanded(open)}
      disableGutters
    >
      <AccordionSummary
        expandIcon={<ExpandMoreIcon />}
        aria-controls="gaia-astrometry-content"
        id="gaia-astrometry-header"
      >
        <Typography sx={{ fontSize: "1.25rem", fontWeight: 400 }}>
          Astrometry
        </Typography>
        {(resolvedGaiaDr3Value || storedGaiaId) && (
          <Typography
            color="text.secondary"
            sx={{ ml: 2, alignSelf: "center" }}
          >
            {resolvedGaiaDr3Value || storedGaiaId}
          </Typography>
        )}
      </AccordionSummary>
      <AccordionDetails>
        {status === "loading" && (
          <div
            style={{
              minHeight: "9rem",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <CircularProgress size={28} />
          </div>
        )}

        {status === "empty" && (
          <Typography variant="body2" color="text.secondary">
            No Gaia DR3 astrometry is available for this source.
          </Typography>
        )}

        {status === "error" && (
          <Typography variant="body2" color="error">
            {errorMessage}
          </Typography>
        )}

        {status === "ready" && astrometry && (
          <Grid container spacing={1.5}>
            <Grid size={{ xs: 12 }}>
              <Typography variant="body2" color="text.secondary">
                Live Gaia DR3 astrometric solution from reference epoch{" "}
                {formatValue(astrometry.ref_epoch, 1)}.
              </Typography>
            </Grid>
            <Grid size={{ xs: 12 }}>
              <Typography variant="body2" color="text.secondary">
                Matched {formatValue(astrometry.match_separation_arcsec, 3)}{" "}
                arcsec from the source coordinates.{" "}
                {astrometry.candidate_count_within_radius ?? "N/A"} Gaia DR3{" "}
                {astrometry.candidate_count_within_radius === 1
                  ? "source lies"
                  : "sources lie"}
                within the {formatValue(astrometry.match_radius_arcsec, 1)}
                -arcsec search radius.
              </Typography>
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="Gaia DR3"
                value={
                  resolvedGaiaDr3Value || `Gaia DR3 ${astrometry.source_id}`
                }
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="Gaia coordinates (ICRS)"
                value={`${formatRightAscension(astrometry.ra)} / ${formatDeclination(astrometry.dec)}`}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="Match separation"
                value={`${formatValue(astrometry.match_separation_arcsec, 3)} arcsec`}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label={`Gaia sources within ${formatValue(astrometry.match_radius_arcsec, 1)} arcsec`}
                value={String(
                  astrometry.candidate_count_within_radius ?? "N/A",
                )}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="Parallax"
                value={`${formatValue(astrometry.parallax_mas)} mas`}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="Parallax Error"
                value={`${formatValue(astrometry.parallax_error_mas)} mas`}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="Proper Motion"
                value={`${formatValue(astrometry.pmra_mas_per_year)} / ${formatValue(astrometry.pmdec_mas_per_year)} mas/yr`}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard
                label="PM Error"
                value={`${formatValue(astrometry.pmra_error_mas_per_year)} / ${formatValue(astrometry.pmdec_error_mas_per_year)} mas/yr`}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 4, lg: 2 }}>
              <SummaryCard label="RUWE" value={formatValue(astrometry.ruwe)} />
            </Grid>
            <Grid size={{ xs: 12 }}>
              <Typography variant="body2">
                <Link
                  href={`https://simbad.u-strasbg.fr/simbad/sim-id?Ident=${encodeURIComponent(
                    resolvedGaiaDr3Value || `Gaia DR3 ${astrometry.source_id}`,
                  )}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open Gaia DR3 source in SIMBAD
                </Link>
              </Typography>
            </Grid>
          </Grid>
        )}
      </AccordionDetails>
    </Accordion>
  );
}

GaiaAstrometryPanel.propTypes = {
  sourceId: PropTypes.string.isRequired,
  storedGaiaId: PropTypes.string,
};
