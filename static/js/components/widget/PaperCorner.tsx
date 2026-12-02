import { useState, type FormEvent } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import ClearIcon from "@mui/icons-material/Clear";
import SearchIcon from "@mui/icons-material/Search";

import {
  useGetPaperCornerQuery,
  useLazySearchPaperCornerQuery,
} from "../../ducks/paperCorner";
import PaperList from "../source/PaperList";
import WidgetCard, { WidgetEmpty } from "./WidgetCard";
import WidgetLoading from "./WidgetLoading";

const PaperCorner = () => {
  const { data, isLoading, isError } = useGetPaperCornerQuery(undefined, {
    refetchOnMountOrArgChange: true,
  });
  const [
    triggerSearch,
    { data: searchData, isFetching: isSearching, isError: isSearchError },
  ] = useLazySearchPaperCornerQuery();

  const [queryInput, setQueryInput] = useState("");
  const [activeQuery, setActiveQuery] = useState<string | null>(null);
  const [mode, setMode] = useState<"semantic" | "keyword">("semantic");

  const runSearch = (nextQuery: string, nextMode: "semantic" | "keyword") => {
    const trimmed = nextQuery.trim();
    if (!trimmed) {
      setActiveQuery(null);
      return;
    }
    setActiveQuery(trimmed);
    triggerSearch({ q: trimmed, mode: nextMode, limit: 10 });
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    runSearch(queryInput, mode);
  };

  const handleClear = () => {
    setQueryInput("");
    setActiveQuery(null);
  };

  const handleToggleMode = () => {
    const nextMode = mode === "semantic" ? "keyword" : "semantic";
    setMode(nextMode);
    if (activeQuery) {
      runSearch(activeQuery, nextMode);
    }
  };

  const showingSearch = activeQuery !== null;
  const papers = showingSearch
    ? (searchData?.papers ?? [])
    : (data?.papers ?? []);
  const busy = showingSearch ? isSearching : isLoading;

  let message = "No matching papers.";
  if (showingSearch) {
    if (isSearchError) message = "Paper search is temporarily unavailable.";
    else message = `No papers matched "${activeQuery}".`;
  } else if (isError) {
    message = "Paper Corner is temporarily unavailable.";
  } else if (!data?.enabled) {
    message = "Paper Corner is disabled.";
  } else if (data.pending) {
    message = "Waiting for the first Paper Corner refresh.";
  }

  return (
    <WidgetCard title="Paper Corner">
      {data?.search_enabled && (
        <Box
          component="form"
          onSubmit={handleSubmit}
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 0.75,
            mb: 1,
          }}
        >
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
                    {(queryInput || activeQuery) && (
                      <IconButton
                        size="small"
                        aria-label="Clear search"
                        onClick={handleClear}
                      >
                        <ClearIcon fontSize="small" />
                      </IconButton>
                    )}
                    <IconButton
                      size="small"
                      type="submit"
                      aria-label="Search papers"
                      disabled={!queryInput.trim() || isSearching}
                    >
                      <SearchIcon fontSize="small" />
                    </IconButton>
                  </InputAdornment>
                ),
              },
            }}
          />
          <Tooltip
            title={
              mode === "semantic"
                ? "Semantic search (click to switch to keyword)"
                : "Keyword search (click to switch to semantic)"
            }
          >
            <Chip
              size="small"
              variant="outlined"
              label={mode === "semantic" ? "Semantic" : "Keyword"}
              onClick={handleToggleMode}
              sx={{ flexShrink: 0 }}
            />
          </Tooltip>
        </Box>
      )}
      {showingSearch && !busy && papers.length > 0 && (
        <Typography
          variant="caption"
          color="text.secondary"
          component="div"
          sx={{ mb: 0.5 }}
        >
          Valency {mode} results for &ldquo;{activeQuery}&rdquo;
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
