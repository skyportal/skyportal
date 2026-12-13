import React, { useEffect, useMemo, useState } from "react";
import PropTypes from "prop-types";
import { Link } from "react-router-dom";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import StyledDataGrid from "../../StyledDataGrid";

export default function SourceExplorerTable({
  columns,
  data,
  totalRows,
  pageNumber,
  numPerPage,
  sortBy,
  sortOrder,
  onTableChange,
}) {
  const [jumpPage, setJumpPage] = useState(String(pageNumber));
  const pageCount = Math.max(1, Math.ceil(totalRows / numPerPage));

  useEffect(() => {
    setJumpPage(String(pageNumber));
  }, [pageNumber]);

  const rows = useMemo(() => {
    const objectIdIndex = columns.indexOf("obj_id");
    return data.map((values, index) => ({
      id: objectIdIndex >= 0 ? values[objectIdIndex] : index,
      ...Object.fromEntries(
        columns.map((column, columnIndex) => [column, values[columnIndex]]),
      ),
    }));
  }, [columns, data]);

  const gridColumns = useMemo(
    () =>
      columns.map((column) => ({
        field: column,
        headerName: column,
        flex: 1,
        minWidth: 160,
        renderCell: ({ value }) =>
          column === "obj_id" ? (
            <Link to={`/source/${value}`}>{value}</Link>
          ) : typeof value === "boolean" ? (
            String(value)
          ) : (
            value
          ),
      })),
    [columns],
  );

  const goToPage = () => {
    const nextPage = Number(jumpPage);
    if (Number.isInteger(nextPage) && nextPage >= 1 && nextPage <= pageCount) {
      onTableChange("changePage", { page: nextPage - 1 });
    }
  };

  return (
    <Stack spacing={1}>
      <Typography variant="h6">Derived Source Table</Typography>
      <Box sx={{ height: 560, width: "100%" }}>
        <StyledDataGrid
          rows={rows}
          columns={gridColumns}
          rowCount={totalRows}
          paginationMode="server"
          sortingMode="server"
          paginationModel={{
            page: Math.max(pageNumber - 1, 0),
            pageSize: numPerPage,
          }}
          onPaginationModelChange={({ page, pageSize }) => {
            if (pageSize !== numPerPage) {
              onTableChange("changeRowsPerPage", { rowsPerPage: pageSize });
            } else if (page !== pageNumber - 1) {
              onTableChange("changePage", { page });
            }
          }}
          sortModel={sortBy ? [{ field: sortBy, sort: sortOrder }] : []}
          onSortModelChange={(model) =>
            onTableChange("sort", {
              sortOrder: model.length
                ? { name: model[0].field, direction: model[0].sort }
                : { name: sortBy, direction: "none" },
            })
          }
          pageSizeOptions={[10, 25, 50, 100]}
          disableColumnFilter
          disableColumnMenu
        />
      </Box>
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: "center", justifyContent: "flex-end" }}
      >
        <TextField
          label="Go to page"
          type="number"
          size="small"
          value={jumpPage}
          onChange={(event) => setJumpPage(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") goToPage();
          }}
          slotProps={{ htmlInput: { min: 1, max: pageCount } }}
          sx={{ width: 120 }}
        />
        <Button onClick={goToPage} disabled={totalRows === 0}>
          Go
        </Button>
      </Stack>
    </Stack>
  );
}

SourceExplorerTable.propTypes = {
  columns: PropTypes.arrayOf(PropTypes.string).isRequired,
  data: PropTypes.arrayOf(
    PropTypes.arrayOf(
      PropTypes.oneOfType([PropTypes.number, PropTypes.string, PropTypes.bool]),
    ),
  ).isRequired,
  totalRows: PropTypes.number.isRequired,
  pageNumber: PropTypes.number.isRequired,
  numPerPage: PropTypes.number.isRequired,
  sortBy: PropTypes.string,
  sortOrder: PropTypes.oneOf(["asc", "desc"]).isRequired,
  onTableChange: PropTypes.func.isRequired,
};

SourceExplorerTable.defaultProps = {
  sortBy: null,
};
