import { useState } from "react";
import { Link } from "react-router-dom";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import useDebounced from "../../hooks/useDebounced";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import {
  QueueItem,
  QueueSource,
  useGetClassificationQueueQuery,
} from "../../ducks/classification_queue";
import { dec_to_dms, ra_to_hours } from "../../units";
import Paper from "../Paper";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import { statusColor } from "../followup_request/status";
import { matchingTableSx } from "../source/AssociatedObjs";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const WINDOWS = [7, 14, 30, 90];

const fromNow = (date: string) => dayjs.utc(`${date}Z`).fromNow();

const itemColor = (item: QueueItem) =>
  item.type === "assignment"
    ? item.status === "complete"
      ? "success"
      : "warning"
    : statusColor(item.status);

const ItemChip = ({ item }: { item: QueueItem }) => {
  const where =
    item.type === "assignment"
      ? `run ${dayjs(item.run!.calendar_date).format("MM/DD")}`
      : item.allocation?.pi;
  const details = [
    item.type === "assignment"
      ? `Assignment on the ${item.run!.calendar_date} run`
      : `Follow-up request, allocation ${item.allocation?.pi ?? ""}${
          item.allocation?.group ? ` (${item.allocation.group})` : ""
        }`,
    `Status: ${item.status}`,
    item.purpose && `Purpose: ${item.purpose}`,
    item.priority != null && `Priority: ${item.priority}`,
    `${fromNow(item.created_at)}${
      item.requester ? ` by ${item.requester.username}` : ""
    }`,
  ].filter(Boolean);
  const chip = (
    <Chip
      size="small"
      variant="outlined"
      color={itemColor(item)}
      clickable={item.type === "assignment"}
      label={
        <Box component="span" sx={{ display: "inline-flex", gap: 0.75 }}>
          <Box component="span" sx={{ fontWeight: 600 }}>
            {item.instrument.name}
          </Box>
          <Box component="span" sx={{ color: "text.secondary" }}>
            {[where, item.status].filter(Boolean).join(" · ")}
          </Box>
        </Box>
      }
      {...(item.type === "assignment" && {
        component: Link,
        to: `/run/${item.run!.id}`,
      })}
    />
  );
  return (
    <Tooltip
      title={
        <Box sx={{ display: "flex", flexDirection: "column" }}>
          {details.map((line) => (
            <span key={line as string}>{line}</span>
          ))}
        </Box>
      }
    >
      {chip}
    </Tooltip>
  );
};

const columns: any[] = [
  {
    field: "obj_id",
    headerName: "Source",
    minWidth: 150,
    sortable: false,
    renderCell: ({ value }: any) => (
      <Link to={`/source/${value}`}>{value}</Link>
    ),
  },
  {
    field: "position",
    headerName: "Position",
    minWidth: 150,
    sortable: false,
    renderCell: ({ row }: { row: QueueSource }) => (
      <Box sx={{ fontFamily: "monospace", fontSize: "0.8rem" }}>
        <div>{ra_to_hours(row.ra, ":")}</div>
        <div>{dec_to_dms(row.dec, ":")}</div>
      </Box>
    ),
  },
  {
    field: "last_detected_mag",
    headerName: "Last mag",
    minWidth: 100,
    sortable: false,
    renderCell: ({ row }: { row: QueueSource }) =>
      row.last_detected_mag != null && (
        <Tooltip
          title={`Last detected ${dayjs(
            (row.last_detected_mjd! - 40587) * 86400000,
          ).fromNow()}`}
        >
          <span>{row.last_detected_mag.toFixed(2)}</span>
        </Tooltip>
      ),
  },
  {
    field: "classification",
    headerName: "Latest classification",
    minWidth: 160,
    sortable: false,
    renderCell: ({ row }: { row: QueueSource }) =>
      row.classification ? (
        <Tooltip title={fromNow(row.classification.created_at)}>
          <span>
            {row.classification.classification}
            {row.classification.probability != null &&
              ` (${row.classification.probability.toFixed(2)})`}
            {row.classification.ml && (
              <Box component="span" sx={{ color: "text.secondary" }}>
                {" ML"}
              </Box>
            )}
          </span>
        </Tooltip>
      ) : (
        <Typography variant="body2" color="text.secondary">
          None
        </Typography>
      ),
  },
  {
    field: "items",
    headerName: "Awaiting on",
    flex: 1,
    minWidth: 300,
    sortable: false,
    renderCell: ({ row }: { row: QueueSource }) => {
      const instruments = new Set(row.items.map((item) => item.instrument.id));
      return (
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 0.75,
          }}
        >
          {instruments.size > 1 && (
            <Tooltip title="Awaiting on several instruments">
              <Chip
                size="small"
                color="warning"
                label={`${instruments.size} instruments`}
              />
            </Tooltip>
          )}
          {row.items.map((item) => (
            <ItemChip key={`${item.type}-${item.id}`} item={item} />
          ))}
        </Box>
      );
    },
  },
];

const QueueToolbar = () => (
  <DataGridToolbar
    title="Awaiting classification"
    showExport={false}
    showQuickFilter={false}
  />
);

const ClassificationQueuePage = () => {
  const [sourceID, setSourceID] = useState("");
  const [instrumentIDs, setInstrumentIDs] = useState<number[]>([]);
  const [groupIDs, setGroupIDs] = useState<number[]>([]);
  const [purpose, setPurpose] = useState("");
  const [days, setDays] = useState(30);
  const [multipleOnly, setMultipleOnly] = useState(false);
  const [paginationModel, setPaginationModel] = useState({
    page: 0,
    pageSize: 25,
  });
  const debouncedSourceID = useDebounced(sourceID, 400);

  const instruments: any[] = (useGetInstrumentsQuery().data as any) ?? [];
  const groups: any[] = useGetGroupsQuery().data?.userAccessible ?? [];
  const { data, isFetching } = useGetClassificationQueueQuery(
    {
      sourceID: debouncedSourceID,
      instrumentIDs,
      groupIDs,
      purpose,
      days,
      multipleOnly,
      pageNumber: paginationModel.page + 1,
      numPerPage: paginationModel.pageSize,
    },
    { refetchOnMountOrArgChange: true },
  );

  const update =
    <T,>(setter: (value: T) => void) =>
    (value: T) => {
      setter(value);
      setPaginationModel((previous) => ({ ...previous, page: 0 }));
    };

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Paper
        sx={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
          alignItems: "center",
          gap: 2,
        }}
      >
        <TextField
          size="small"
          label="Source ID"
          value={sourceID}
          onChange={(e) => update(setSourceID)(e.target.value)}
        />
        <Autocomplete
          size="small"
          multiple
          options={instruments}
          getOptionLabel={(instrument: any) => instrument.name}
          value={instruments.filter(({ id }) => instrumentIDs.includes(id))}
          onChange={(_e, selected) =>
            update(setInstrumentIDs)(selected.map(({ id }: any) => id))
          }
          renderInput={(params) => (
            <TextField {...params} label="Instruments" />
          )}
        />
        <Autocomplete
          size="small"
          multiple
          options={groups}
          getOptionLabel={(group: any) => group.name}
          value={groups.filter(({ id }) => groupIDs.includes(id))}
          onChange={(_e, selected) =>
            update(setGroupIDs)(selected.map(({ id }: any) => id))
          }
          renderInput={(params) => <TextField {...params} label="Groups" />}
        />
        <TextField
          select
          size="small"
          label="Assignment purpose"
          value={purpose}
          onChange={(e) => update(setPurpose)(e.target.value)}
        >
          <MenuItem value="">Any</MenuItem>
          {ASSIGNMENT_PURPOSES.map(({ value, label }) => (
            <MenuItem value={value} key={value}>
              {label}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          select
          size="small"
          label="Requested in the last"
          value={days}
          onChange={(e) => update(setDays)(Number(e.target.value))}
        >
          {WINDOWS.map((value) => (
            <MenuItem value={value} key={value}>
              {`${value} days`}
            </MenuItem>
          ))}
        </TextField>
        <FormControlLabel
          control={
            <Checkbox
              checked={multipleOnly}
              onChange={(e) => update(setMultipleOnly)(e.target.checked)}
            />
          }
          label="Several instruments only"
        />
      </Paper>
      <StyledDataGrid
        height="auto"
        getRowHeight={() => "auto"}
        getRowId={(row: QueueSource) => row.obj_id}
        sx={matchingTableSx}
        rows={data?.sources ?? []}
        columns={columns}
        loading={isFetching}
        localeText={{ noRowsLabel: "No source awaiting classification." }}
        paginationMode="server"
        rowCount={data?.totalMatches ?? 0}
        paginationModel={paginationModel}
        onPaginationModelChange={setPaginationModel}
        pageSizeOptions={[25, 50, 100]}
        disableColumnFilter
        disableColumnSorting
        slots={{ toolbar: QueueToolbar }}
        showToolbar
      />
    </Box>
  );
};

export default ClassificationQueuePage;
