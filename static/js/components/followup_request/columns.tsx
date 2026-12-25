import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Tooltip from "@mui/material/Tooltip";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";

import { formatDuration } from "../../utils/format";
import JsonCell from "../JsonCell";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";
import { statusColor } from "./status";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const linkColumn = (
  field: string,
  headerName: string,
  getValue: (row: any) => any,
  getPath: (row: any) => string,
) => ({
  field,
  headerName,
  flex: 1,
  minWidth: 120,
  valueGetter: (_value: any, row: any) => getValue(row),
  renderCell: ({ row, value }: any) => <Link to={getPath(row)}>{value}</Link>,
});

export const requesterColumn = linkColumn(
  "requester.username",
  "Requester",
  (row) => row.requester?.username,
  (row) => `/user/${row.requester?.id}`,
);

export const groupColumn = linkColumn(
  "allocation.group.name",
  "Group",
  (row) => row.allocation?.group?.name,
  (row) => `/group/${row.allocation?.group?.id}`,
);

export const allocationColumn = linkColumn(
  "allocation.pi",
  "PI",
  (row) => row.allocation?.pi,
  (row) => `/allocation/${row.allocation?.id}`,
);

export const objectColumn = {
  ...linkColumn(
    "obj",
    "Object",
    (row) => row.obj_id,
    (row) => `/source/${row.obj_id}`,
  ),
  minWidth: 140,
};

const PURPOSE_LABELS: Record<string, string> = Object.fromEntries(
  ASSIGNMENT_PURPOSES.map(({ value, label }) => [value, label]),
);

export const purposeColumn = {
  field: "purpose",
  headerName: "Purpose",
  minWidth: 135,
  sortable: false,
  type: "singleSelect",
  valueOptions: ASSIGNMENT_PURPOSES,
  renderCell: ({ value }: any) =>
    value ? (
      <Chip
        size="small"
        variant="outlined"
        label={PURPOSE_LABELS[value] ?? value}
      />
    ) : null,
};

export const statusColumn = {
  field: "status",
  headerName: "Status",
  flex: 1,
  minWidth: 150,
  hideable: false,
  renderCell: ({ value }: any) => (
    <Tooltip title={value}>
      <Chip
        size="small"
        variant="outlined"
        label={value}
        color={statusColor(value)}
        sx={{ maxWidth: "100%" }}
      />
    </Tooltip>
  ),
};

export const requestedColumn = {
  field: "created_at",
  headerName: "Requested",
  minWidth: 130,
  renderCell: ({ value }: any) =>
    value && (
      <Tooltip
        title={`${dayjs.utc(`${value}Z`).format("YYYY-MM-DD HH:mm")} UTC`}
      >
        <span>{dayjs.utc(`${value}Z`).fromNow()}</span>
      </Tooltip>
    ),
};

export const durationColumn = {
  field: "duration",
  headerName: "Duration",
  minWidth: 100,
  valueFormatter: (value: number | null) => formatDuration(value),
};

export const transactionsColumn = {
  field: "Transactions",
  headerName: "Transactions",
  flex: 1,
  minWidth: 150,
  sortable: false,
  filterable: false,
  renderCell: ({ row }: any) => <JsonCell data={row.transactions} />,
};

export const actionsColumn = (
  field: string,
  headerName: string,
  width: number,
  render: (row: any) => ReactNode,
) => ({
  field,
  headerName,
  renderHeader: () => null,
  width,
  hideable: false,
  sortable: false,
  filterable: false,
  disableColumnMenu: true,
  renderCell: ({ row }: any) => (
    <Box sx={{ display: "flex", alignItems: "center", height: "100%" }}>
      {render(row)}
    </Box>
  ),
});
