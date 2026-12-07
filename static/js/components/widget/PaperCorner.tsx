import { useState, type FormEvent } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Collapse from "@mui/material/Collapse";
import FormControl from "@mui/material/FormControl";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ClearIcon from "@mui/icons-material/Clear";
import FilterListIcon from "@mui/icons-material/FilterList";
import SearchIcon from "@mui/icons-material/Search";

import {
  useGetPaperCornerQuery,
  useLazySearchPaperCornerQuery,
  type PaperCornerFeedArgs,
  type PaperCornerSearchArgs,
  type PaperSearchMode,
  type PaperSortBy,
} from "../../ducks/paperCorner";
import PaperList from "../source/PaperList";
import WidgetCard, { WidgetEmpty } from "./WidgetCard";
import WidgetLoading from "./WidgetLoading";

type TimePreset = "any" | "30d" | "180d" | "365d";

const MODE_ORDER: PaperSearchMode[] = ["semantic", "keyword", "title"];
const MODE_LABELS: Record<PaperSearchMode, string> = {
  semantic: "Semantic",
  keyword: "Keyword",
  title: "Title",
};

const CATEGORY_OPTIONS = [
  { value: "", label: "Default (astro-ph)" },
  { value: "astro-ph.HE", label: "astro-ph.HE (High Energy)" },
  { value: "astro-ph.SR", label: "astro-ph.SR (Solar & Stellar)" },
  { value: "astro-ph.GA", label: "astro-ph.GA (Galaxies)" },
  { value: "astro-ph.CO", label: "astro-ph.CO (Cosmology)" },
  { value: "astro-ph.IM", label: "astro-ph.IM (Instrumentation)" },
  { value: "astro-ph.EP", label: "astro-ph.EP (Earth & Planetary)" },
  { value: "gr-qc", label: "gr-qc (General Relativity)" },
  { value: "all", label: "All categories" },
];

const daysAgoIso = (days: number): string => {
  const dt = new Date(Date.now() - days * 86400 * 1000);
  return dt.toISOString().slice(0, 10);
};

const DATE_RE = /^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?$/;

const validDate = (value: string): string => {
  const trimmed = value.trim();
  return DATE_RE.test(trimmed) ? trimmed : "";
};

const PaperCorner = () => {
  const [queryInput, setQueryInput] = useState("");
  const [mode, setMode] = useState<PaperSearchMode>("semantic");
  const [showFilters, setShowFilters] = useState(false);

  // Filter controls (time window applies to both cached feed and Valency search)
  const [timePreset, setTimePreset] = useState<TimePreset>("any");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [author, setAuthor] = useState("");
  const [category, setCategory] = useState("");
  const [sortBy, setSortBy] = useState<PaperSortBy>("relevance");
  const [hubOnly, setHubOnly] = useState(false);

  // Active Valency search snapshot (null => show cached saved-source Paper Corner feed)
  const [activeSearch, setActiveSearch] =
    useState<PaperCornerSearchArgs | null>(null);

  const feedStart = validDate(startDate);
  const feedEnd = validDate(endDate);
  const feedArgs: PaperCornerFeedArgs | undefined =
    feedStart || feedEnd
      ? {
          ...(feedStart ? { startDate: feedStart } : {}),
          ...(feedEnd ? { endDate: feedEnd } : {}),
        }
      : undefined;

  const { data, isLoading, isError } = useGetPaperCornerQuery(feedArgs, {
    refetchOnMountOrArgChange: true,
  });
  const [
    triggerSearch,
    { data: searchData, isFetching: isSearching, isError: isSearchError },
  ] = useLazySearchPaperCornerQuery();

  const buildSearchArgs = (
    overrides?: Partial<PaperCornerSearchArgs>,
  ): PaperCornerSearchArgs => {
    const q = (overrides?.q ?? queryInput).trim();
    const effStart = (overrides?.startDate ?? startDate).trim();
    const effEnd = (overrides?.endDate ?? endDate).trim();
    const effAuthor = (overrides?.author ?? author).trim();
    const effCategory = (overrides?.category ?? category).trim();
    const effMode = overrides?.mode ?? mode;
    const effSort = overrides?.sortBy ?? sortBy;
    const effHubOnly = overrides?.hubOnly ?? hubOnly;
    const args: PaperCornerSearchArgs = {
      mode: effMode,
      sortBy: effSort,
      limit: 10,
      hubOnly: effHubOnly,
      search: true,
    };
    if (q) args.q = q;
    if (effStart) args.startDate = effStart;
    if (effEnd) args.endDate = effEnd;
    if (effAuthor) args.author = effAuthor;
    if (effCategory) args.category = effCategory;
    return args;
  };

  const hasValencyFilter = (args: PaperCornerSearchArgs) =>
    Boolean(
      args.q ||
      args.author ||
      args.category ||
      args.hubOnly ||
      args.startDate ||
      args.endDate,
    );

  const runSearch = (overrides?: Partial<PaperCornerSearchArgs>) => {
    const args = buildSearchArgs(overrides);
    if (!hasValencyFilter(args)) {
      setActiveSearch(null);
      return;
    }
    setActiveSearch(args);
    triggerSearch(args);
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    runSearch();
  };

  const handleClear = () => {
    setQueryInput("");
    setAuthor("");
    setCategory("");
    setStartDate("");
    setEndDate("");
    setTimePreset("any");
    setSortBy("relevance");
    setHubOnly(false);
    setActiveSearch(null);
  };

  const handleCycleMode = () => {
    const nextMode =
      MODE_ORDER[(MODE_ORDER.indexOf(mode) + 1) % MODE_ORDER.length] ??
      "semantic";
    setMode(nextMode);
    if (activeSearch) {
      runSearch({ mode: nextMode });
    }
  };

  const handleSelectPreset = (preset: TimePreset) => {
    setTimePreset(preset);
    const nextStart =
      preset === "30d"
        ? daysAgoIso(30)
        : preset === "180d"
          ? daysAgoIso(180)
          : preset === "365d"
            ? daysAgoIso(365)
            : "";
    setStartDate(nextStart);
    setEndDate("");
    if (activeSearch) {
      runSearch({ startDate: nextStart, endDate: "" });
    }
  };

  const handleToggleSort = () => {
    const nextSort: PaperSortBy =
      sortBy === "relevance" ? "citations" : "relevance";
    setSortBy(nextSort);
    if (activeSearch) {
      runSearch({ sortBy: nextSort });
    }
  };

  const handleToggleHubOnly = () => {
    const nextHub = !hubOnly;
    setHubOnly(nextHub);
    if (activeSearch || nextHub) {
      runSearch({ hubOnly: nextHub });
    }
  };

  const activeFilterCount =
    (startDate.trim() || endDate.trim() ? 1 : 0) +
    (author.trim() ? 1 : 0) +
    (category ? 1 : 0) +
    (sortBy === "citations" ? 1 : 0) +
    (hubOnly ? 1 : 0);

  const showingSearch = activeSearch !== null;
  const papers = showingSearch
    ? (searchData?.papers ?? [])
    : (data?.papers ?? []);
  const busy = showingSearch ? isSearching : isLoading;
  const canSubmitSearch = hasValencyFilter(buildSearchArgs());

  let message = "No matching papers.";
  if (showingSearch) {
    if (isSearchError) message = "Paper search is temporarily unavailable.";
    else if (activeSearch.q) message = `No papers matched "${activeSearch.q}".`;
    else message = "No papers matched the selected Valency filters.";
  } else if (isError) {
    message = "Paper Corner is temporarily unavailable.";
  } else if (!data?.enabled) {
    message = "Paper Corner is disabled.";
  } else if (data.pending) {
    message = "Waiting for the first Paper Corner refresh.";
  }

  const searchSummaryBits: string[] = [];
  if (activeSearch?.q) searchSummaryBits.push(`"${activeSearch.q}"`);
  if (activeSearch?.author)
    searchSummaryBits.push(`author:${activeSearch.author}`);
  if (activeSearch?.category) searchSummaryBits.push(activeSearch.category);
  if (activeSearch?.startDate || activeSearch?.endDate) {
    searchSummaryBits.push(
      `${activeSearch.startDate ?? "…"}–${activeSearch.endDate ?? "now"}`,
    );
  }
  if (activeSearch?.hubOnly) searchSummaryBits.push("Hub only");
  if (activeSearch?.sortBy === "citations")
    searchSummaryBits.push("by citations");

  return (
    <WidgetCard title="Paper Corner">
      {(data?.search_enabled || data?.enabled) && (
        <Box component="form" onSubmit={handleSubmit} sx={{ mb: 1 }}>
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              gap: 0.75,
            }}
          >
            {data?.search_enabled && (
              <>
                <TextField
                  size="small"
                  fullWidth
                  placeholder="Search papers via Valency…"
                  value={queryInput}
                  onChange={(e) => setQueryInput(e.target.value)}
                  slotProps={{
                    input: {
                      endAdornment: (
                        <InputAdornment position="end">
                          {(queryInput ||
                            activeSearch ||
                            activeFilterCount > 0) && (
                            <IconButton
                              size="small"
                              aria-label="Clear search and filters"
                              onClick={handleClear}
                            >
                              <ClearIcon fontSize="small" />
                            </IconButton>
                          )}
                          <IconButton
                            size="small"
                            type="submit"
                            aria-label="Search papers"
                            disabled={!canSubmitSearch || isSearching}
                          >
                            <SearchIcon fontSize="small" />
                          </IconButton>
                        </InputAdornment>
                      ),
                    },
                  }}
                />
                <Tooltip
                  title={`Search mode: ${MODE_LABELS[mode]} (click to cycle Semantic / Keyword / Title)`}
                >
                  <Chip
                    size="small"
                    variant="outlined"
                    label={MODE_LABELS[mode]}
                    onClick={handleCycleMode}
                    sx={{ flexShrink: 0 }}
                  />
                </Tooltip>
              </>
            )}
            <Tooltip title="Filter by date, author, subfield, sort, or Valency Hub">
              <IconButton
                size="small"
                aria-label="Toggle paper filters"
                color={
                  showFilters || activeFilterCount > 0 ? "primary" : "default"
                }
                onClick={() => setShowFilters((prev) => !prev)}
              >
                <FilterListIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          </Box>

          <Collapse in={showFilters}>
            <Stack
              spacing={1}
              sx={{
                mt: 1,
                p: 1,
                borderRadius: 1,
                bgcolor: "action.hover",
              }}
            >
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  flexWrap: "wrap",
                  gap: 0.5,
                }}
              >
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ mr: 0.5 }}
                >
                  Time:
                </Typography>
                {(
                  [
                    ["any", "Any"],
                    ["30d", "30d"],
                    ["180d", "6m"],
                    ["365d", "1y"],
                  ] as const
                ).map(([preset, label]) => (
                  <Chip
                    key={preset}
                    size="small"
                    label={label}
                    color={timePreset === preset ? "primary" : "default"}
                    variant={timePreset === preset ? "filled" : "outlined"}
                    onClick={() => handleSelectPreset(preset)}
                  />
                ))}
              </Box>

              <Box sx={{ display: "flex", gap: 0.75, flexWrap: "wrap" }}>
                <TextField
                  size="small"
                  label="Start date"
                  placeholder="YYYY-MM-DD"
                  value={startDate}
                  onChange={(e) => {
                    setTimePreset("any");
                    setStartDate(e.target.value);
                  }}
                  sx={{ flex: "1 1 110px" }}
                />
                <TextField
                  size="small"
                  label="End date"
                  placeholder="YYYY-MM-DD"
                  value={endDate}
                  onChange={(e) => {
                    setTimePreset("any");
                    setEndDate(e.target.value);
                  }}
                  sx={{ flex: "1 1 110px" }}
                />
              </Box>

              {data?.search_enabled && (
                <>
                  <Box sx={{ display: "flex", gap: 0.75, flexWrap: "wrap" }}>
                    <TextField
                      size="small"
                      label="Author"
                      placeholder="e.g. Andreoni"
                      value={author}
                      onChange={(e) => setAuthor(e.target.value)}
                      sx={{ flex: "1 1 120px" }}
                    />
                    <FormControl size="small" sx={{ flex: "1 1 140px" }}>
                      <InputLabel id="paper-corner-category-label">
                        Category
                      </InputLabel>
                      <Select
                        labelId="paper-corner-category-label"
                        label="Category"
                        value={category}
                        onChange={(e) => {
                          const nextCat = String(e.target.value);
                          setCategory(nextCat);
                          if (activeSearch) {
                            runSearch({ category: nextCat });
                          }
                        }}
                      >
                        {CATEGORY_OPTIONS.map((opt) => (
                          <MenuItem key={opt.value} value={opt.value}>
                            {opt.label}
                          </MenuItem>
                        ))}
                      </Select>
                    </FormControl>
                  </Box>

                  <Box
                    sx={{
                      display: "flex",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: 0.5,
                    }}
                  >
                    <Chip
                      size="small"
                      variant={sortBy === "citations" ? "filled" : "outlined"}
                      color={sortBy === "citations" ? "primary" : "default"}
                      label={
                        sortBy === "citations"
                          ? "Sort: Citations"
                          : "Sort: Relevance"
                      }
                      onClick={handleToggleSort}
                    />
                    <Chip
                      size="small"
                      variant={hubOnly ? "filled" : "outlined"}
                      color={hubOnly ? "primary" : "default"}
                      label="Valency Hub only"
                      onClick={handleToggleHubOnly}
                    />
                    <Chip
                      size="small"
                      color="primary"
                      label="Apply"
                      disabled={!canSubmitSearch || isSearching}
                      onClick={() => runSearch()}
                    />
                  </Box>
                </>
              )}
            </Stack>
          </Collapse>
        </Box>
      )}
      {showingSearch && !busy && papers.length > 0 && (
        <Typography
          variant="caption"
          color="text.secondary"
          component="div"
          sx={{ mb: 0.5 }}
        >
          Valency {activeSearch.mode ?? "semantic"} results
          {searchSummaryBits.length > 0
            ? ` (${searchSummaryBits.join(" · ")})`
            : ""}
        </Typography>
      )}
      {busy ? (
        <WidgetLoading />
      ) : papers.length ? (
        <PaperList papers={papers} linkSources={!showingSearch} />
      ) : (
        <WidgetEmpty>
          <span role="status">{message}</span>
        </WidgetEmpty>
      )}
    </WidgetCard>
  );
};

export default PaperCorner;
