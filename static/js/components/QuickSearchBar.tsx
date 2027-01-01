import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { makeStyles } from "tss-react/mui";
import Select from "@mui/material/Select";
import MenuItem from "@mui/material/MenuItem";
import Checkbox from "@mui/material/Checkbox";
import SearchableSelect from "./SearchableSelect";

import { useAppDispatch } from "../types/hooks";
import useDebounced from "../hooks/useDebounced";
import { GET } from "../API";

const SEARCH_TYPES = [
  "Objects",
  "Source comments",
  "GCN Events",
  "GCN comments",
  "Users",
] as const;
type SearchType = (typeof SEARCH_TYPES)[number];
const DEFAULT_TYPES: SearchType[] = ["Objects", "GCN Events", "Users"];

const useStyles = makeStyles()((theme) => ({
  root: {
    "& .MuiOutlinedInput-root": {
      backgroundColor: theme.palette.primary.light,
      borderColor: theme.palette.primary.light,
      borderRadius: "0 1rem 1rem 0",
      "& fieldset": {
        borderColor: theme.palette.primary.light,
      },
      "&:hover fieldset": {
        borderColor: theme.palette.primary.light,
      },
      "&.Mui-focused fieldset": {
        borderColor: theme.palette.primary.light,
      },
    },
    margin: 0,
    padding: 0,
  },
  typeSelect: {
    fontWeight: "bold",
    color: "white",
    backgroundColor: theme.palette.primary.light,
    borderColor: theme.palette.primary.light,
    borderRadius: "1rem 0 0 1rem",
    "& .MuiSelect-icon": {
      color: "white",
    },
    "& fieldset": {
      borderColor: theme.palette.primary.light,
    },
    margin: 0,
    padding: 0,
  },
  textField: {
    fontWeight: "bold",
    color: "white",
  },
}));

// Results are already filtered on the server, so preserve all backend matches
// (including mpc_name, secondary GCN aliases, and other server-matched fields).
const filterOptions = (opts: any[]) => opts;

const QuickSearchBar = () => {
  const { classes } = useStyles();
  const dispatch = useAppDispatch();
  const navigate = useNavigate();

  const [options, setOptions] = useState<any[]>([]);
  const [value, setValue] = useState<any>(null);
  const [inputValue, setInputValue] = useState("");
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [types, setTypes] = useState<SearchType[]>(DEFAULT_TYPES);

  const debouncedInputValue = useDebounced(inputValue, 500);
  const cache = useRef<Record<string, any>>({});

  useEffect(() => {
    const get = async (
      searchType: SearchType,
      val: string,
      numPerPage: number,
    ) => {
      if (searchType === "GCN Events") {
        return dispatch(
          GET(
            `/api/gcn_event?partialdateobs=${encodeURIComponent(val)}&pageNumber=1&numPerPage=${numPerPage}`,
            "skyportal/FETCH_AUTOCOMPLETE_GCN_EVENTS",
          ),
        );
      }
      if (searchType === "Objects") {
        const [sourcesResponse, candidatesResponse]: any[] = await Promise.all([
          dispatch(
            GET(
              `/api/sources?sourceID=${encodeURIComponent(val)}&pageNumber=1&numPerPage=${numPerPage}&includeComments=false&removeNested=true`,
              "skyportal/FETCH_AUTOCOMPLETE_SOURCES",
            ),
          ),
          dispatch(
            GET(
              `/api/candidates?objID=${encodeURIComponent(val)}&nameOnly=true&numPerPage=${numPerPage}`,
              "skyportal/FETCH_AUTOCOMPLETE_CANDIDATES",
            ),
          ),
        ]);
        const sources: any[] = sourcesResponse?.data?.sources ?? [];
        const candidates: any[] = candidatesResponse?.data?.candidates ?? [];
        const sourceIds = new Set(sources.map(({ id }) => id));
        return {
          data: [
            ...sources,
            ...candidates.filter(({ id }) => !sourceIds.has(id)),
          ],
        };
      }
      if (searchType === "Source comments") {
        return dispatch(
          GET(
            `/api/sources/comments?text=${encodeURIComponent(val)}&pageNumber=1&numPerPage=${numPerPage}`,
            "skyportal/FETCH_AUTOCOMPLETE_SOURCE_COMMENTS",
          ),
        );
      }
      if (searchType === "GCN comments") {
        return dispatch(
          GET(
            `/api/gcn_event/comments?text=${encodeURIComponent(val)}&pageNumber=1&numPerPage=${numPerPage}`,
            "skyportal/FETCH_AUTOCOMPLETE_SOURCE_COMMENTS",
          ),
        );
      }
      if (searchType === "Users") {
        return dispatch(
          GET(
            `/api/user?name=${encodeURIComponent(val)}&slim=true&numPerPage=${numPerPage}`,
            "skyportal/FETCH_AUTOCOMPLETE_USERS",
          ),
        );
      }
      return undefined;
    };

    const toOptions = (searchType: SearchType, response: any) => {
      let matchingEntries: any = [];
      if (searchType === "GCN Events") {
        matchingEntries = response?.data?.events;
      } else if (
        ["Objects", "Source comments", "GCN comments"].includes(searchType)
      ) {
        matchingEntries = response?.data;
      } else if (searchType === "Users") {
        matchingEntries = response?.data?.users;
      }
      if (!matchingEntries) {
        return [];
      }
      return Object.keys(matchingEntries)
        .map((key) => {
          if (searchType === "GCN Events") {
            const aliases: string[] = matchingEntries[key].aliases || [];
            let name = matchingEntries[key].dateobs;
            if (aliases.length > 0) {
              name = `${name} (${aliases.join(", ")})`;
            }
            const match_name = [matchingEntries[key].dateobs, ...aliases].join(
              " ",
            );
            return {
              id: matchingEntries[key].dateobs,
              name,
              match_name,
            };
          }
          if (searchType === "Objects") {
            const entry = matchingEntries[key];
            const extraNames = [entry?.tns_name, entry?.mpc_name].filter(
              (v: any) => typeof v === "string" && v.length > 0,
            );
            const name =
              extraNames.length > 0
                ? `${entry.id} (${extraNames.join(", ")})`
                : entry.id;
            let match_name = entry.id;
            if (entry?.mpc_name?.length > 0) {
              match_name = `${match_name} ${entry.mpc_name} ${entry.mpc_name.replace(/\s/g, "")}`;
            }
            if (entry?.tns_name?.length > 0) {
              match_name = `${match_name} ${
                entry.tns_name
              } ${entry.tns_name?.replace(/\s/g, "")}`;
              // if the tns_name starts with AT, also add to the match_name the name without SN instead of AT
              // and vice versa. That way if a user searches for an object by AT name but the object
              // has been classified as SN, the search will still match, and vice versa.
              if (entry.tns_name.startsWith("AT")) {
                const sn_name = entry.tns_name.replace("AT", "SN");
                match_name = `${match_name} ${sn_name} ${sn_name.replace(
                  /\s/g,
                  "",
                )}`;
              } else if (entry.tns_name.startsWith("SN")) {
                const sn_name = entry.tns_name.replace("SN", "AT");
                match_name = `${match_name} ${sn_name} ${sn_name.replace(
                  /\s/g,
                  "",
                )}`;
              }
            }
            return {
              id: entry.id,
              name,
              match_name,
            };
          }
          if (searchType === "Source comments") {
            // comments here have a text field (that we are searching for a match) and an obj_id field
            return {
              id: matchingEntries[key].obj_id,
              name: `${matchingEntries[key].obj_id} - ${matchingEntries[key].text}`,
              match_name: `${matchingEntries[key].obj_id} ${matchingEntries[key].text}`,
            };
          }
          if (searchType === "GCN comments") {
            // comments here have a text field (that we are searching for a match) and an dateobs field
            return {
              id: matchingEntries[key].dateobs,
              name: `${matchingEntries[key].dateobs} - ${matchingEntries[key].text}`,
              match_name: `${matchingEntries[key].dateobs} ${matchingEntries[key].text}`,
            };
          }
          if (searchType === "Users") {
            const { id, username, first_name, last_name } =
              matchingEntries[key];
            const fullName = [first_name, last_name].filter(Boolean).join(" ");
            return {
              id,
              name: fullName ? `${fullName} (${username})` : username,
              match_name: `${username} ${fullName}`,
            };
          }
          // fallback
          return {
            id: matchingEntries[key].id,
            name: matchingEntries[key].id,
            match_name: matchingEntries[key].id,
          };
        })
        .map((option) => ({ ...option, type: searchType }));
    };

    if (debouncedInputValue === "") {
      setOptions([]);
      setOpen(false);
      setLoading(false);
      return undefined;
    }

    let cancelled = false;
    let pending = types.length;
    const numPerPage = types.length > 1 ? 5 : 25;
    const results: Partial<Record<SearchType, any[]>> = {};
    setLoading(true);
    types.forEach(async (searchType) => {
      const key = `${searchType} ${numPerPage} ${debouncedInputValue}`;
      if (!cache.current[key]) {
        const response = await get(searchType, debouncedInputValue, numPerPage);
        cache.current[key] = toOptions(searchType, response);
      }
      if (cancelled) {
        return;
      }
      results[searchType] = cache.current[key];
      pending -= 1;
      setLoading(pending > 0);
      setOptions(types.flatMap((t) => results[t] ?? []));
      setOpen(true);
    });
    return () => {
      cancelled = true;
    };
  }, [dispatch, debouncedInputValue, types]);

  const handleChangeTypes = (event: any) => {
    const selected: SearchType[] = event.target.value;
    if (selected.length > 0) {
      setTypes(
        SEARCH_TYPES.filter((searchType) => selected.includes(searchType)),
      );
    }
  };

  const goToPage = (id: any, resourceType: string) => {
    if (["Objects", "Source comments"].includes(resourceType)) {
      navigate(`/source/${id}`);
    } else if (["GCN Events", "GCN comments"].includes(resourceType)) {
      navigate(`/gcn_events/${id}`);
    } else if (resourceType === "Users") {
      navigate(`/user/${id}`);
    }
  };

  return (
    <div
      data-testid="tour-search"
      style={{
        display: "flex",
        flexDirection: "row",
        alignItems: "center",
        width: "100%",
        justifyContent: "flex-end",
      }}
    >
      <Select
        id="type-select"
        multiple
        value={types}
        onChange={handleChangeTypes}
        renderValue={(selected) => {
          if (selected.length === SEARCH_TYPES.length) {
            return "All";
          }
          return selected.length > 1
            ? `${selected[0]} +${selected.length - 1}`
            : selected[0];
        }}
        size="small"
        className={classes.typeSelect}
      >
        {SEARCH_TYPES.map((searchType) => (
          <MenuItem key={searchType} value={searchType} dense>
            <Checkbox
              checked={types.includes(searchType)}
              size="small"
              sx={{ p: 0, mr: 1 }}
            />
            {searchType}
          </MenuItem>
        ))}
      </Select>
      <SearchableSelect
        id="quick-search-bar"
        classes={{ root: classes.root, paper: (classes as any).paper }}
        getOptionLabel={(option) => option.name || ""}
        filterOptions={filterOptions}
        onInputChange={(_e, val) => setInputValue(val)}
        onChange={(_event, newValue: any, reason) => {
          if (reason === "selectOption") {
            setInputValue("");
            setValue(null);
            setOptions([]);
            setOpen(false);
            goToPage(newValue.id, newValue.type);
          } else if (reason === "clear") {
            setValue(null);
            setOpen(false);
          } else {
            setValue(newValue);
          }
        }}
        onClose={() => setOpen(false)}
        groupBy={types.length > 1 ? (option) => option.type : undefined}
        noOptionsText={
          types.length > 1 ? "No matching results." : `No matching ${types[0]}.`
        }
        options={options}
        open={open}
        loading={loading}
        clearOnEscape
        clearOnBlur
        blurOnSelect
        selectOnFocus
        limitTags={15}
        value={value}
        popupIcon={null}
        placeholder="Search"
        textFieldProps={{
          slotProps: {
            input: { className: classes.textField },
          },
        }}
      />
    </div>
  );
};

export default QuickSearchBar;
