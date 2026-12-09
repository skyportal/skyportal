import { useState } from "react";

import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import InputAdornment from "@mui/material/InputAdornment";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import SearchIcon from "@mui/icons-material/Search";

import { useGetConfigQuery } from "../../ducks/config";

interface CheckboxGroup {
  id: number;
  name: string;
  nickname?: string | null;
}

interface GroupCheckboxListProps {
  groups: CheckboxGroup[];
  selected: number[];
  onChange: (ids: number[]) => void;
}

const GroupCheckboxList = ({
  groups,
  selected,
  onChange,
}: GroupCheckboxListProps) => {
  const [query, setQuery] = useState("");
  const [selectedOnly, setSelectedOnly] = useState(false);
  const { publicGroupName } = (useGetConfigQuery().data as any) ?? {};
  const publicGroup = groups.find((group) => group.name === publicGroupName);
  const search = query.trim().toLowerCase();
  const label = (group: CheckboxGroup) =>
    group.id === publicGroup?.id ? "All-users group" : group.name;
  const shown = [
    ...(publicGroup ? [publicGroup] : []),
    ...groups.filter((group) => group.id !== publicGroup?.id),
  ].filter(
    (group) =>
      (!selectedOnly || selected.includes(group.id)) &&
      [label(group), group.name, group.nickname].some((text) =>
        text?.toLowerCase().includes(search),
      ),
  );

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: 1,
        width: 560,
        maxWidth: "100%",
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 2 }}>
        <TextField
          autoFocus
          size="small"
          placeholder="Search groups"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          sx={{ flex: 1 }}
          slotProps={{
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon fontSize="small" />
                </InputAdornment>
              ),
            },
          }}
        />
        <FormControlLabel
          control={
            <Checkbox
              checked={selectedOnly}
              onChange={(_, checked) => setSelectedOnly(checked)}
            />
          }
          label="Selected only"
          sx={{ mr: 0, whiteSpace: "nowrap" }}
        />
      </Box>
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          columnGap: 1,
          maxHeight: "50vh",
          overflowY: "auto",
        }}
      >
        {shown.map((group) => (
          <FormControlLabel
            key={group.id}
            control={
              <Checkbox
                checked={selected.includes(group.id)}
                onChange={(_, checked) =>
                  onChange(
                    checked
                      ? [...selected, group.id]
                      : selected.filter((id) => id !== group.id),
                  )
                }
                data-testid={`groupCheckbox-${group.id}`}
              />
            }
            label={label(group)}
            sx={group.id === publicGroup?.id ? { color: "primary.main" } : {}}
          />
        ))}
        {shown.length === 0 && (
          <Typography sx={{ color: "text.secondary", py: 1 }}>
            No matching group.
          </Typography>
        )}
      </Box>
    </Box>
  );
};

export default GroupCheckboxList;
