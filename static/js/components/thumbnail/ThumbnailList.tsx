import { ReactNode, useEffect, useState } from "react";
import dayjs from "dayjs";

import Box from "@mui/material/Box";
import Grid from "@mui/material/Grid";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import CircularProgress from "@mui/material/CircularProgress";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AddPhotoAlternateOutlinedIcon from "@mui/icons-material/AddPhotoAlternateOutlined";

import Thumbnail from "./Thumbnail";
import SegmentedControl from "../SegmentedControl";
import { useGenerateSurveyThumbnailMutation } from "../../ducks/candidate/candidates";

const ALERT_THUMBNAIL_TYPES = ["new", "ref", "sub"];
const ARCHIVAL_THUMBNAIL_TYPES = [
  "sdss",
  "ls",
  "ps1",
  "sm",
  "hst",
  "chandra",
  "jwst",
];
const CUTOUT_TYPE = "cutout";
const ON_DEMAND_TYPES = ["sm", "hst", "chandra", "jwst"];
const PS1_MIN_DEC = -30;
export const FETCHED_TYPES = ["sdss", "ls"];
const MAXIMUM_NB_OF_RETRIES = 3;
const MAX_VISIBLE_THUMBNAILS = 3;
const thumbnailTypes = [
  ...ALERT_THUMBNAIL_TYPES,
  CUTOUT_TYPE,
  ...ARCHIVAL_THUMBNAIL_TYPES,
];
export const SURVEY_FIELD_OF_VIEW_ARCSEC: Record<string, number> = {
  ZTF: 64,
  LSST: 6,
  DECAM: 17,
  ROMAN: 10,
};

const formatFieldOfView = (arcsec: number) =>
  arcsec >= 60
    ? `${Math.round(arcsec / 60)}′`
    : `${arcsec < 10 ? Number(arcsec.toFixed(1)) : Math.round(arcsec)}″`;

export const isPlaceholder = (src?: string | null) =>
  !src ||
  src.includes("outside_survey") ||
  src.includes("currently_unavailable");

export const twoMassUrl = (ra: number, dec: number) =>
  `https://alasky.cds.unistra.fr/hips-image-services/hips2fits?hips=CDS%2FP%2F2MASS%2Fcolor&format=jpg&width=320&height=320&fov=0.02&projection=TAN&coordsys=icrs&ra=${ra}&dec=${dec}`;

interface Tile {
  key: string;
  name: string;
  label?: string | undefined;
  survey?: string | undefined;
  detail?: string | undefined;
  fieldOfView?: number | undefined;
  message?: string | undefined;
  src: string;
  grayscale: boolean;
}

interface TileGroup {
  key: string;
  label: string;
  tiles: Tile[];
}

interface Block {
  group: TileGroup;
  tiles: Tile[];
}

const toTile = (t: any): Tile => ({
  key: `${t.id}`,
  name: t.type,
  label: t.label ?? undefined,
  src: t.public_url,
  grayscale: t.is_grayscale,
});

const timestamp = (t: any) => {
  const stamp = t.observed_at ?? t.modified ?? t.created_at;
  return stamp ? dayjs(stamp) : null;
};

const latestTimestamp = (thumbnails: any[]) =>
  thumbnails
    .map(timestamp)
    .reduce((a, b) => (a && (!b || a.isAfter(b)) ? a : b), null);

const alertTile = (t: any): Tile => ({
  ...toTile(t),
  survey: t.survey ?? undefined,
  detail:
    t.type === "new" && t.observed_at
      ? dayjs(t.observed_at).format("YYYY-MM-DD")
      : undefined,
  fieldOfView: t.field_of_view ?? SURVEY_FIELD_OF_VIEW_ARCSEC[t.survey ?? ""],
});

const alertGroups = (sortedThumbnails: any[], objID?: string) => {
  const bySurvey = new Map<string, any[]>();
  sortedThumbnails
    .filter((t) => ALERT_THUMBNAIL_TYPES.includes(t.type))
    .forEach((t) => {
      const survey = t.survey ?? "";
      const group = bySurvey.get(survey) ?? [];
      if (!group.some((g) => g.type === t.type)) {
        bySurvey.set(survey, [...group, t]);
      }
    });

  return [...bySurvey.entries()]
    .map(([survey, group]) => ({
      survey,
      group,
      own: group.some((t) => t.obj_id === objID),
      updated: latestTimestamp(group),
    }))
    .sort(
      (a, b) =>
        Number(b.own) - Number(a.own) ||
        (b.updated?.valueOf() ?? 0) - (a.updated?.valueOf() ?? 0),
    )
    .map(({ survey, group }): TileGroup => ({
      key: survey || "alert",
      label: survey || "Alert",
      tiles: ALERT_THUMBNAIL_TYPES.flatMap((type) =>
        group.filter((t) => t.type === type),
      ).map(alertTile),
    }));
};

const packRows = (groups: TileGroup[], perRow: number) => {
  const rows: Block[][] = [];
  let used = perRow;
  groups.forEach((group) => {
    for (let i = 0; i < group.tiles.length; i += perRow) {
      const tiles = group.tiles.slice(i, i + perRow);
      if (used + tiles.length > perRow) {
        rows.push([]);
        used = 0;
      }
      rows[rows.length - 1]!.push({ group, tiles });
      used += tiles.length;
    }
  });
  return rows;
};

const pageLabels = (pages: Block[][][]) => {
  const labels = pages.map((page) =>
    [...new Set(page.flat().map((block) => block.group.label))].join(" · "),
  );
  return labels.map((label, i) => {
    const count = labels.filter((l) => l === label).length;
    if (count === 1) return label;
    return `${label} ${labels.slice(0, i + 1).filter((l) => l === label).length}`;
  });
};

interface FetchedCutout {
  url?: string;
  message?: string;
  unavailable?: boolean;
}

const fetchCutout = async (
  src: string,
  name: string,
  signal: AbortSignal,
  retry = 0,
): Promise<FetchedCutout> => {
  const response = await fetch(src, { signal });
  if (response.status === 429) {
    if (retry >= MAXIMUM_NB_OF_RETRIES) return { message: "Too Many Requests" };
    await new Promise((resolve) => setTimeout(resolve, 2000));
    return fetchCutout(src, name, signal, retry + 1);
  }
  if (
    response.status === 404 &&
    response.statusText.includes("(ra, dec) is outside")
  ) {
    return { unavailable: true };
  }
  if (!response.ok) return { message: "Unavailable" };
  const blob = await response.blob();
  // Legacy Survey answers outside its footprint with a small grey placeholder.
  if (name === "ls" && blob.size < 1500) return { unavailable: true };
  return { url: URL.createObjectURL(blob) };
};

export const useFetchedCutouts = (thumbnails: any[]) => {
  const requests = JSON.stringify(
    thumbnails
      .filter(
        (t) => FETCHED_TYPES.includes(t.type) && !isPlaceholder(t.public_url),
      )
      .map((t) => [`${t.id}`, t.type, t.public_url]),
  );
  const [results, setResults] = useState<Record<string, FetchedCutout>>({});

  useEffect(() => {
    const controller = new AbortController();
    const urls: string[] = [];
    setResults({});
    (JSON.parse(requests) as [string, string, string][]).forEach(
      ([key, name, src]) => {
        fetchCutout(src, name, controller.signal)
          .catch((): FetchedCutout => ({ message: "Unavailable" }))
          .then((result) => {
            if (controller.signal.aborted) {
              if (result.url) URL.revokeObjectURL(result.url);
              return;
            }
            if (result.url) urls.push(result.url);
            setResults((prev) => ({ ...prev, [key]: result }));
          });
      },
    );
    return () => {
      controller.abort();
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [requests]);

  return results;
};

interface ThumbnailListProps {
  ra: number;
  dec: number;
  thumbnails: any[];
  useGrid?: boolean | undefined;
  size?: string | undefined;
  minSize?: string | null | undefined;
  maxSize?: string | null | undefined;
  noMargin?: boolean | undefined;
  titleSize?: string | undefined;
  displayTypes?: string[] | undefined;
  objID?: string | undefined;
  columns?: number | undefined;
  footer?: ReactNode;
  show2Mass?: boolean;
  archival?: boolean;
}

const ThumbnailList = ({
  ra,
  dec,
  thumbnails,
  useGrid = true,
  size = "13rem",
  minSize = null,
  maxSize = null,
  noMargin = false,
  titleSize = "0.875rem",
  displayTypes = thumbnailTypes,
  objID = undefined,
  columns = undefined,
  footer,
  show2Mass = false,
  archival = true,
}: ThumbnailListProps) => {
  const [pageIndex, setPageIndex] = useState(0);
  const [sameScale, setSameScale] = useState(false);
  useEffect(() => setPageIndex(0), [objID]);
  const [generateSurveyThumbnail, { isLoading: onDemandLoading }] =
    useGenerateSurveyThumbnailMutation();

  const sortedThumbnails = [...(thumbnails ?? [])]
    .filter((t) => displayTypes.includes(t.type))
    .sort((a, b) => dayjs(b.created_at).diff(a.created_at));

  const latestArchival = (archival ? ARCHIVAL_THUMBNAIL_TYPES : []).flatMap(
    (type) => sortedThumbnails.filter((t) => t.type === type).slice(0, 1),
  );
  const fetched = useFetchedCutouts(latestArchival);
  const archivalTiles = latestArchival.flatMap((t): Tile[] => {
    if (!FETCHED_TYPES.includes(t.type)) return [toTile(t)];
    const result = fetched[`${t.id}`];
    if (!result || result.unavailable) return [];
    return [
      {
        ...toTile(t),
        src: result.url ?? t.public_url,
        message: result.message,
      },
    ];
  });

  const fetchesDone = latestArchival.every(
    (t) =>
      !FETCHED_TYPES.includes(t.type) ||
      isPlaceholder(t.public_url) ||
      fetched[`${t.id}`],
  );
  const noArchivalImage = archivalTiles.every(
    (t) => isPlaceholder(t.src) || t.message,
  );
  if (
    (show2Mass ||
      (latestArchival.length > 0 && fetchesDone && noArchivalImage)) &&
    Number.isFinite(ra) &&
    Number.isFinite(dec)
  ) {
    archivalTiles.push({
      key: "2mass",
      name: "2mass",
      src: twoMassUrl(ra, dec),
      grayscale: false,
      fieldOfView: 72,
    });
  }

  // Upload order, so the uploader decides how their cutouts line up.
  const cutoutTiles = sortedThumbnails
    .filter((t) => t.type === CUTOUT_TYPE)
    .sort((a, b) => a.id - b.id)
    .map(toTile);

  const groups = [
    ...alertGroups(sortedThumbnails, objID),
    { key: "cutouts", label: "Cutouts", tiles: cutoutTiles },
    { key: "archival", label: "Archival", tiles: archivalTiles },
  ]
    .map((group) => ({
      ...group,
      tiles: group.tiles.filter((t) => !isPlaceholder(t.src)),
    }))
    .filter((group) => group.tiles.length > 0);

  const perRow = columns ?? MAX_VISIBLE_THUMBNAILS;
  const rowsPerPage = columns ? 2 : 1;
  const rows = packRows(groups, perRow);
  const pages: Block[][][] = [];
  for (let i = 0; i < rows.length; i += rowsPerPage) {
    pages.push(rows.slice(i, i + rowsPerPage));
  }
  const currentPage = Math.min(pageIndex, Math.max(0, pages.length - 1));
  const track = columns ? "minmax(0, 1fr)" : "max-content";

  const shown = new Set(
    (pages[currentPage] ?? []).flat().flatMap((block) => block.tiles),
  );
  const preload = JSON.stringify(
    pages
      .flat(2)
      .flatMap((block) => block.tiles)
      .filter((t) => !shown.has(t))
      .map((t) => t.src)
      .filter((src) => !src.startsWith("blob:") && !src.startsWith("data:")),
  );
  useEffect(() => {
    (JSON.parse(preload) as string[]).forEach((src) => {
      new Image().src = src;
    });
  }, [preload]);

  const fieldsOfView = [
    ...new Set(
      groups.flatMap((group) => group.tiles.map((t) => t.fieldOfView ?? 0)),
    ),
  ].filter(Boolean);
  const widestFieldOfView = Math.max(...fieldsOfView);
  const scaleMatched = sameScale && fieldsOfView.length > 1;
  const mixedScalesShown =
    new Set([...shown].map((t) => t.fieldOfView).filter(Boolean)).size > 1;

  const hasArchival = (types: string[]) =>
    latestArchival.some(
      (t) => types.includes(t.type) && !isPlaceholder(t.public_url),
    );
  const missingPS1 = dec > PS1_MIN_DEC && !hasArchival(["ps1"]);
  const missingOnDemand = !hasArchival(ON_DEMAND_TYPES);
  const showOnDemandButton =
    archival && Boolean(objID) && (missingPS1 || missingOnDemand);
  const requestedSurveys = [
    ...(missingPS1 ? ["PS1"] : []),
    ...(missingOnDemand ? ["SkyMapper", "HST", "Chandra", "JWST"] : []),
  ].join(", ");
  const requestCutouts = () => {
    if (!objID) return;
    generateSurveyThumbnail({
      objID,
      types: [
        ...(missingPS1 ? ["ps1"] : []),
        ...(missingOnDemand ? ON_DEMAND_TYPES : []),
      ],
    });
  };

  const pageRows = pages[currentPage] ?? [];
  const lastRowCount =
    pageRows[pageRows.length - 1]?.flatMap((b) => b.tiles).length ?? 0;
  const lastPage = currentPage === pages.length - 1;
  const freeSlot =
    pageRows.length === 0
      ? { row: 1, column: 1 }
      : lastPage && lastRowCount < perRow
        ? { row: pageRows.length, column: lastRowCount + 1 }
        : lastPage && pageRows.length < rowsPerPage
          ? { row: pageRows.length + 1, column: 1 }
          : null;

  const renderTile = (tile: Tile) => (
    <Thumbnail
      ra={ra}
      dec={dec}
      name={tile.name}
      label={tile.label}
      survey={tile.survey}
      detail={tile.detail}
      fieldOfView={
        tile.fieldOfView
          ? formatFieldOfView(
              scaleMatched ? widestFieldOfView : tile.fieldOfView,
            )
          : undefined
      }
      zoom={
        scaleMatched && tile.fieldOfView
          ? tile.fieldOfView / widestFieldOfView
          : 1
      }
      src={tile.src}
      size={size}
      minSize={minSize ?? size}
      maxSize={maxSize ?? size}
      noMargin={!useGrid && noMargin}
      grayscale={tile.grayscale}
      titleSize={titleSize}
      message={tile.message}
    />
  );

  const onDemandTile = (
    <Tooltip title={`Fetch ${requestedSurveys} cutouts`}>
      <ButtonBase
        onClick={requestCutouts}
        disabled={onDemandLoading}
        sx={{
          width: "100%",
          height: "100%",
          minHeight: "6rem",
          border: 1,
          borderStyle: "dashed",
          borderColor: "divider",
          borderRadius: 1,
          flexDirection: "column",
          gap: 0.5,
          color: "text.secondary",
          fontSize: "0.75rem",
          "&:hover": { borderColor: "primary.main", color: "primary.main" },
        }}
      >
        {onDemandLoading ? (
          <CircularProgress size={20} />
        ) : (
          <AddPhotoAlternateOutlinedIcon />
        )}
        More cutouts
      </ButtonBase>
    </Tooltip>
  );

  const onDemandButton = (
    <Tooltip title={`Fetch ${requestedSurveys} cutouts`}>
      <span>
        <Button
          size="small"
          onClick={requestCutouts}
          disabled={onDemandLoading}
          endIcon={<AddPhotoAlternateOutlinedIcon />}
          sx={{ textTransform: "none" }}
        >
          More cutouts
        </Button>
      </span>
    </Tooltip>
  );

  const content = (
    <Box
      sx={{ display: "flex", flexDirection: "column", gap: 1, height: "100%" }}
    >
      {pages.length > 1 && (
        <Tabs
          value={currentPage}
          onChange={(_, value) => setPageIndex(value)}
          variant="fullWidth"
          sx={{
            minHeight: "auto",
            borderBottom: 1,
            borderColor: "divider",
            "& .MuiTab-root": {
              minHeight: "auto",
              padding: "0.4rem 0.75rem",
              fontSize: "0.8rem",
              fontWeight: "bold",
              textTransform: "none",
            },
          }}
        >
          {pageLabels(pages).map((label) => (
            <Tab key={label} label={label} />
          ))}
        </Tabs>
      )}
      <Box
        sx={{
          display: "grid",
          gap: 1,
          gridTemplateColumns: `repeat(${perRow}, ${track})`,
        }}
      >
        {pageRows.flatMap((row, rowIndex) =>
          row
            .flatMap((block) => block.tiles)
            .map((tile, columnIndex) => (
              <Box
                key={tile.key}
                sx={{
                  gridRow: rowIndex + 1,
                  gridColumn: columnIndex + 1,
                  minWidth: 0,
                }}
              >
                {renderTile(tile)}
              </Box>
            )),
        )}
        {showOnDemandButton && freeSlot && (
          <Box sx={{ gridRow: freeSlot.row, gridColumn: freeSlot.column }}>
            {onDemandTile}
          </Box>
        )}
      </Box>
      {(footer || mixedScalesShown || (showOnDemandButton && !freeSlot)) && (
        <Box
          sx={{
            mt: "auto",
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1,
          }}
        >
          <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
            {showOnDemandButton && !freeSlot && onDemandButton}
            {footer}
          </Box>
          {mixedScalesShown && (
            <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
              <Typography variant="caption" color="text.secondary">
                Field of view
              </Typography>
              <SegmentedControl
                size="small"
                value={sameScale}
                onChange={setSameScale}
                options={[
                  { value: false, label: "Native" },
                  { value: true, label: "Same" },
                ]}
              />
            </Box>
          )}
        </Box>
      )}
    </Box>
  );

  if (!useGrid && !columns) return <Grid>{content}</Grid>;
  return content;
};

export default ThumbnailList;
