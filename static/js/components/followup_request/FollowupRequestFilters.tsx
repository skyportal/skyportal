import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";

import { useGetFollowupRequestsQuery } from "../../ducks/followup_requests";
import { useGetUsersQuery } from "../../ducks/users";
import Paper from "../Paper";
import {
  DateTimeField,
  StatusHeader,
  TimeWindowControl,
} from "../StatusSummary";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";
import RequestStatusTiles, { type StatusCount } from "./RequestStatusTiles";
import useTriggeredAllocations from "./useTriggeredAllocations";

export interface FollowupRequestFiltersState {
  windowKey: string;
  startDate?: string | undefined;
  endDate?: string | undefined;
  status?: string | undefined;
  statusReason?: string | undefined;
  purpose?: string | undefined;
  sourceID?: string | undefined;
  instrumentID?: number | undefined;
  allocationID?: number | undefined;
  requesters?: number[] | undefined;
  priorityThreshold?: number | undefined;
  observationStartDate?: string | undefined;
  observationEndDate?: string | undefined;
}

interface FollowupRequestFiltersProps {
  filters: FollowupRequestFiltersState;
  onChange: (changes: Partial<FollowupRequestFiltersState>) => void;
  countParams: Record<string, any>;
}

const FollowupRequestFilters = ({
  filters,
  onChange,
  countParams,
}: FollowupRequestFiltersProps) => {
  const { allocations, instruments } = useTriggeredAllocations();
  const users = useGetUsersQuery().data?.users ?? [];

  const statusCounts: StatusCount[] | undefined = (
    useGetFollowupRequestsQuery({ ...countParams, statusCounts: true })
      .data as any
  )?.statusCounts;

  const instrumentAllocations = allocations.filter(
    ({ instrument_id }) =>
      !filters.instrumentID || instrument_id === filters.instrumentID,
  );
  const allocationLabel = (allocation: any) =>
    `${allocation.pi} (${
      instruments.find(({ id }: any) => id === allocation.instrument_id)?.name
    })`;

  return (
    <Paper sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <StatusHeader title="Follow-up health">
        <TimeWindowControl
          value={filters.windowKey}
          onChange={(windowKey) => onChange({ windowKey })}
          customRange={{
            startDate: filters.startDate,
            endDate: filters.endDate,
            onChange,
          }}
        />
      </StatusHeader>
      <RequestStatusTiles
        statusCounts={statusCounts}
        status={filters.status}
        statusReason={filters.statusReason}
        onChange={onChange}
        emptyLabel="No follow-up requests match this window and these filters."
      />
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
          gap: 2,
        }}
      >
        <TextField
          size="small"
          label="Source ID"
          name="sourceID"
          value={filters.sourceID ?? ""}
          onChange={(e) => onChange({ sourceID: e.target.value })}
        />
        <Autocomplete
          size="small"
          options={instruments}
          value={
            instruments.find(({ id }: any) => id === filters.instrumentID) ??
            null
          }
          onChange={(_e, instrument) =>
            onChange({
              instrumentID: instrument?.id,
              allocationID: undefined,
            })
          }
          renderInput={(params) => <TextField {...params} label="Instrument" />}
        />
        <Autocomplete
          size="small"
          options={instrumentAllocations}
          getOptionLabel={allocationLabel}
          value={
            allocations.find(({ id }) => id === filters.allocationID) ?? null
          }
          onChange={(_e, allocation) =>
            onChange({ allocationID: allocation?.id })
          }
          renderInput={(params) => <TextField {...params} label="Allocation" />}
        />
        <Autocomplete
          size="small"
          multiple
          options={users}
          getOptionLabel={(user: any) => user.username}
          value={users.filter(({ id }: any) =>
            filters.requesters?.includes(id),
          )}
          onChange={(_e, selected) =>
            onChange({ requesters: selected.map(({ id }: any) => id) })
          }
          renderInput={(params) => <TextField {...params} label="Requesters" />}
        />
        <TextField
          select
          size="small"
          label="Purpose"
          value={filters.purpose ?? ""}
          onChange={(e) => onChange({ purpose: e.target.value || undefined })}
        >
          <MenuItem value="">Any</MenuItem>
          {ASSIGNMENT_PURPOSES.map(({ value, label }) => (
            <MenuItem value={value} key={value}>
              {label}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          size="small"
          type="number"
          label="Minimum priority"
          value={filters.priorityThreshold ?? ""}
          onChange={(e) =>
            onChange({
              priorityThreshold:
                e.target.value === "" ? undefined : Number(e.target.value),
            })
          }
        />
        <DateTimeField
          label="Observation from"
          value={filters.observationStartDate}
          onChange={(observationStartDate) =>
            onChange({ observationStartDate })
          }
        />
        <DateTimeField
          label="Observation to"
          value={filters.observationEndDate}
          onChange={(observationEndDate) => onChange({ observationEndDate })}
        />
      </Box>
    </Paper>
  );
};

export default FollowupRequestFilters;
