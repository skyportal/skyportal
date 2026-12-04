import { useState, type FormEvent } from "react";
import { skipToken } from "@reduxjs/toolkit/query";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { alpha, type Theme } from "@mui/material/styles";

import {
  useCrossmatchLocalCatalogsQuery,
  useLazyCrossmatchLocalCatalogsQuery,
  useLazyResolveLocalCatalogQuery,
  useListLocalCatalogsQuery,
  type Matches,
} from "../../ducks/localCatalogs";

type Match = Matches["matches"][number];

// rows shown before "Show more"
const COLLAPSED_ROWS = 10;

const overline = {
  fontSize: "0.65rem",
  fontWeight: 600,
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "text.secondary",
} as const;

const accent = (theme: Theme) =>
  theme.palette.mode === "dark"
    ? theme.palette.secondary.main
    : theme.palette.primary.main;

// shadows at the top/bottom edge appear only while there is more to scroll
const scrollShadows = (theme: Theme) => {
  const paper = theme.palette.background.paper;
  const shadow = alpha(theme.palette.text.primary, 0.18);
  return {
    background: `linear-gradient(${paper} 30%, transparent) top,
      linear-gradient(transparent, ${paper} 70%) bottom,
      radial-gradient(farthest-side at 50% 0, ${shadow}, transparent) top,
      radial-gradient(farthest-side at 50% 100%, ${shadow}, transparent) bottom`,
    backgroundRepeat: "no-repeat",
    backgroundSize: "100% 2.5rem, 100% 2.5rem, 100% 0.75rem, 100% 0.75rem",
    backgroundAttachment: "local, local, scroll, scroll",
  };
};

const bySeparation = (a: Match, b: Match) =>
  (a.separation_arcsec ?? Infinity) - (b.separation_arcsec ?? Infinity);

const ellipsis = {
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
} as const;

// fixed widths keep the columns aligned across rows
const MatchRow = ({
  match,
  positionWidth,
}: {
  match: Match;
  positionWidth: string;
}) => (
  <Box
    sx={{
      display: "grid",
      gridTemplateColumns: `minmax(0, 1fr) 4.5rem 5rem ${positionWidth}`,
      alignItems: "baseline",
      columnGap: 1.5,
      px: 1,
      py: 0.25,
      fontSize: "0.8125rem",
      borderRadius: 0.5,
      "&:hover": { bgcolor: "action.hover" },
    }}
  >
    <Box sx={{ ...ellipsis, fontWeight: 600 }} title={match.name}>
      {match.url ? (
        <Link
          href={match.url}
          target="_blank"
          rel="noopener noreferrer"
          underline="hover"
          sx={{ color: accent }}
        >
          {match.name}
        </Link>
      ) : (
        match.name
      )}
    </Box>
    <Box
      sx={{ ...ellipsis, color: "text.secondary" }}
      title={match.object_type ?? undefined}
    >
      {match.object_type}
    </Box>
    <Box sx={{ ...ellipsis, ...overline }} title={match.catalog_name}>
      {match.catalog_name}
    </Box>
    <Box
      sx={{
        textAlign: "right",
        fontVariantNumeric: "tabular-nums",
        color: "text.secondary",
        whiteSpace: "nowrap",
      }}
    >
      {match.match_type === "footprint"
        ? "footprint"
        : match.separation_arcsec != null
          ? `${match.separation_arcsec.toFixed(2)}″`
          : match.ra != null && match.dec != null
            ? `${match.ra.toFixed(4)}, ${match.dec.toFixed(4)}`
            : "—"}
    </Box>
  </Box>
);

const CatalogMatches = ({ data }: { data: Matches }) => {
  const [catalog, setCatalog] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  if (!data.matches.length) {
    return <Typography>No catalog matches.</Typography>;
  }
  const counts = new Map<string, { name: string; count: number }>();
  data.matches.forEach((match) => {
    const entry = counts.get(match.catalog);
    counts.set(match.catalog, {
      name: match.catalog_name,
      count: (entry?.count ?? 0) + 1,
    });
  });
  const active = catalog != null && counts.has(catalog) ? catalog : null;
  const filtered = data.matches
    .filter((match) => active == null || match.catalog === active)
    .sort(bySeparation);
  const shown = expanded ? filtered : filtered.slice(0, COLLAPSED_ROWS);
  // name lookups have no separation, so show coordinates instead
  const positionWidth = filtered.some(
    (match) =>
      match.match_type !== "footprint" && match.separation_arcsec == null,
  )
    ? "9.5rem"
    : "4.5rem";
  const select = (value: string | null) => {
    setCatalog(value);
    setExpanded(false);
  };
  return (
    <Stack spacing={1}>
      {counts.size > 1 && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
          <Chip
            size="small"
            label={`All ${data.matches.length}`}
            color={active == null ? "primary" : "default"}
            variant={active == null ? "filled" : "outlined"}
            onClick={() => select(null)}
          />
          {[...counts].map(([id, { name, count }]) => (
            <Chip
              key={id}
              size="small"
              label={`${name} ${count}`}
              color={active === id ? "primary" : "default"}
              variant={active === id ? "filled" : "outlined"}
              onClick={() => select(id)}
            />
          ))}
        </Box>
      )}
      <Box
        sx={(theme) => ({
          border: 1,
          borderColor: "divider",
          borderRadius: 1,
          py: 0.25,
          // grows a few rows when expanded, then scrolls
          maxHeight: expanded ? "22rem" : undefined,
          overflowY: "auto",
          ...scrollShadows(theme),
        })}
      >
        {shown.map((match) => (
          <MatchRow
            key={`${match.catalog}:${match.external_id}`}
            match={match}
            positionWidth={positionWidth}
          />
        ))}
      </Box>
      {filtered.length > COLLAPSED_ROWS && (
        <Box>
          <Button
            size="small"
            onClick={() => setExpanded(!expanded)}
            sx={{ textTransform: "none" }}
          >
            {expanded
              ? "Show fewer"
              : `Show ${filtered.length - COLLAPSED_ROWS} more`}
          </Button>
        </Box>
      )}
      {data.truncated && <Typography>More matches are available.</Typography>}
    </Stack>
  );
};

export const SourceCatalogMatches = ({
  ra,
  dec,
  enabled,
}: {
  ra: number | null;
  dec: number | null;
  enabled: boolean;
}) => {
  const { data } = useCrossmatchLocalCatalogsQuery(
    enabled && ra != null && dec != null ? { ra, dec } : skipToken,
  );
  if (!data?.matches.length) {
    return null;
  }
  return (
    <Stack spacing={1} sx={{ mt: 2 }}>
      <Typography variant="subtitle2">
        Local catalog matches ({data.matches.length})
      </Typography>
      <CatalogMatches data={data} />
    </Stack>
  );
};

const CatalogSearch = () => {
  const { data: catalogs = [] } = useListLocalCatalogsQuery();
  const [catalog, setCatalog] = useState("");
  const [mode, setMode] = useState("name");
  const [resolve, named] = useLazyResolveLocalCatalogQuery();
  const [crossmatch, positional] = useLazyCrossmatchLocalCatalogsQuery();
  const result = mode === "name" ? named : positional;
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const scope = catalog ? { catalog } : {};
    if (mode === "name") {
      void resolve({ ...scope, name: String(values.get("name")) });
    } else {
      void crossmatch({
        ...scope,
        ra: Number(values.get("ra")),
        dec: Number(values.get("dec")),
        radius_arcsec: Number(values.get("radius")),
      });
    }
  };

  return (
    <Paper sx={{ m: 2, p: 2 }}>
      <Stack spacing={2}>
        <Typography variant="h6">Search catalogs</Typography>
        <Stack
          component="form"
          direction={{ xs: "column", md: "row" }}
          spacing={1}
          onSubmit={submit}
        >
          <TextField
            select
            size="small"
            label="Catalog"
            value={catalog}
            onChange={(event) => setCatalog(event.target.value)}
            sx={{ minWidth: "12rem" }}
          >
            <MenuItem value="">All catalogs</MenuItem>
            {catalogs.map((item) => (
              <MenuItem key={item.id} value={item.id}>
                {item.name}
                {item.release ? ` (${item.release})` : ""}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label="Search by"
            value={mode}
            onChange={(event) => setMode(event.target.value)}
            sx={{ minWidth: "8rem" }}
          >
            <MenuItem value="name">Name</MenuItem>
            <MenuItem value="position">Position</MenuItem>
          </TextField>
          {mode === "name" ? (
            <TextField name="name" size="small" label="Object name" required />
          ) : (
            <>
              <TextField
                name="ra"
                size="small"
                label="RA (°)"
                type="number"
                slotProps={{ htmlInput: { min: 0, max: 360, step: "any" } }}
                required
              />
              <TextField
                name="dec"
                size="small"
                label="Dec (°)"
                type="number"
                slotProps={{ htmlInput: { min: -90, max: 90, step: "any" } }}
                required
              />
              <TextField
                name="radius"
                size="small"
                label="Radius (″)"
                type="number"
                defaultValue={30}
                slotProps={{ htmlInput: { min: 0, max: 3600, step: "any" } }}
                required
              />
            </>
          )}
          <Button
            type="submit"
            variant="contained"
            disabled={result.isFetching}
          >
            Search
          </Button>
        </Stack>
        {result.isFetching && <Typography>Searching…</Typography>}
        {result.isError && (
          <Typography color="error">Catalog search failed.</Typography>
        )}
        {!result.isFetching && !result.isError && result.data && (
          <CatalogMatches data={result.data} />
        )}
      </Stack>
    </Paper>
  );
};

export default CatalogSearch;
