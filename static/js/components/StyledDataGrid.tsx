import {
  DataGrid,
  Toolbar,
  ToolbarButton,
  ColumnsPanelTrigger,
  FilterPanelTrigger,
  ExportCsv,
  QuickFilter,
  QuickFilterControl,
} from "@mui/x-data-grid";
import {
  TextField,
  Tooltip,
  InputAdornment,
  Typography,
  Box,
} from "@mui/material";
import { styled } from "@mui/material/styles";
import ViewColumnIcon from "@mui/icons-material/ViewColumn";
import FilterListIcon from "@mui/icons-material/FilterList";
import FileDownloadIcon from "@mui/icons-material/FileDownload";
import SearchIcon from "@mui/icons-material/Search";
import CloseIcon from "@mui/icons-material/Close";
import UnfoldMoreIcon from "@mui/icons-material/UnfoldMore";
import UnfoldLessIcon from "@mui/icons-material/UnfoldLess";
import { type ReactNode, useContext } from "react";

import CollapseToggle from "./analysis/CollapseToggle";
import { ExpandAllContext, ExpandAllProvider } from "./ExpandableCell";

export const FULL_PAGE_HEIGHT = "calc(100vh - 5.25rem)";
export const FULL_PAGE_HEIGHT_WITH_TABS = "calc(100vh - 5.25rem - 49px - 1rem)";

const baseSx = (theme: any) => ({
  border: `1px solid ${theme.palette.divider}`,
  borderRadius: 1,
  overflow: "hidden",
  "& .MuiDataGrid-cell": {
    paddingInline: "0.75rem",
    borderColor: theme.palette.divider,
  },
  "& .MuiDataGrid-row--dynamicHeight > .MuiDataGrid-cell": {
    paddingBlock: "0.5rem",
    alignContent: "center",
  },
  "& .MuiDataGrid-columnHeaders": {
    borderBottom: `1px solid ${theme.palette.divider}`,
  },
  "& .MuiDataGrid-columnHeader": {
    padding: "0.5rem 0.75rem",
    backgroundColor:
      theme.palette.mode === "dark"
        ? theme.palette.grey[900]
        : theme.palette.grey[100],
  },
  "& .MuiDataGrid-columnHeaderTitle": {
    fontWeight: 600,
  },
  "& .MuiDataGrid-row:hover": {
    backgroundColor: theme.palette.action.hover,
  },
  // Default <p>/heading margins clip text in compact rows.
  "& .MuiDataGrid-cell p, & .MuiDataGrid-cell h1, & .MuiDataGrid-cell h2, & .MuiDataGrid-cell h3, & .MuiDataGrid-cell h4, & .MuiDataGrid-cell h5, & .MuiDataGrid-cell h6":
    {
      margin: 0,
    },
  "& .MuiDataGrid-cell:focus, & .MuiDataGrid-cell:focus-within": {
    outline: "none",
  },
  // Keep pagination controls clear of the floating bottom-right Assistant FAB.
  [theme.breakpoints.up("sm")]: {
    "& .MuiDataGrid-footerContainer": {
      paddingRight: "4.5rem",
    },
  },
});

const collapsedSx = {
  "& .MuiDataGrid-toolbar": { borderBottom: 0 },
  "& .MuiDataGrid-main, & .MuiDataGrid-footerContainer": { display: "none" },
};

interface StyledDataGridProps {
  sx?: any;
  initialState?: any;
  height?: string;
  collapsed?: boolean;
  [key: string]: any;
}

const LooseDataGrid = DataGrid as any;

const StyledDataGrid = ({
  sx,
  initialState,
  height,
  collapsed = false,
  ...props
}: StyledDataGridProps) => (
  <ExpandAllProvider>
    <LooseDataGrid
      density="standard"
      disableRowSelectionOnClick
      autoHeight={height === "auto"}
      sx={[
        baseSx,
        // DataGrid's default flex: 1 overrides height inside flex columns.
        !!height && height !== "auto" && { height, flex: "none" },
        ...(Array.isArray(sx) ? sx : [sx]),
        collapsed && collapsedSx,
      ]}
      initialState={{
        ...initialState,
        pagination: {
          ...initialState?.pagination,
          paginationModel: {
            pageSize: 25,
            ...initialState?.pagination?.paginationModel,
          },
        },
      }}
      {...props}
    />
  </ExpandAllProvider>
);

const WrappingToolbar = styled(Toolbar)(({ theme }) => ({
  [theme.breakpoints.down("sm")]: { flexWrap: "wrap", flex: "none" },
}));

const ExpandAllButton = () => {
  const { expandAll, setExpandAll } = useContext(ExpandAllContext);
  const label = expandAll ? "Collapse all" : "Expand all";
  return (
    <Tooltip title={label}>
      <ToolbarButton
        aria-label={label}
        onClick={() => setExpandAll(!expandAll)}
      >
        {expandAll ? (
          <UnfoldLessIcon fontSize="small" />
        ) : (
          <UnfoldMoreIcon fontSize="small" />
        )}
      </ToolbarButton>
    </Tooltip>
  );
};

export const DataGridToolbar = ({
  children,
  title,
  open = true,
  onToggle,
  showColumns = true,
  showQuickFilter = true,
  showFilter = false,
  showExport = true,
  showExpandAll = false,
  quickFilterTestId,
  leading,
  onClose,
  closeTestId,
}: {
  children?: any;
  title?: ReactNode;
  open?: boolean;
  onToggle?: () => void;
  showColumns?: boolean;
  showQuickFilter?: boolean;
  showFilter?: boolean;
  showExport?: boolean;
  showExpandAll?: boolean;
  quickFilterTestId?: string;
  // Rendered after the title, before the column/filter/export icons.
  leading?: any;
  onClose?: () => void;
  closeTestId?: string;
}) => (
  <WrappingToolbar>
    {title && (
      <Box
        onClick={onToggle}
        sx={{
          flexGrow: 1,
          alignSelf: "stretch",
          display: "flex",
          alignItems: "center",
          ...(onToggle && {
            my: -0.75,
            ml: -1,
            pl: 1,
            whiteSpace: "nowrap",
            cursor: "pointer",
            userSelect: "none",
          }),
        }}
      >
        <Typography variant="h6" sx={{ ml: 1, mr: 1 }}>
          {title}
          {onToggle && (
            <CollapseToggle open={open} onToggle={onToggle} label="table" />
          )}
        </Typography>
      </Box>
    )}
    {open && leading}
    {open && showExpandAll && <ExpandAllButton />}
    {open && showColumns && (
      <Tooltip title="Columns">
        <ColumnsPanelTrigger
          render={
            <ToolbarButton
              aria-label="Columns"
              data-testid="datagrid-columns-button"
            />
          }
        >
          <ViewColumnIcon fontSize="small" />
        </ColumnsPanelTrigger>
      </Tooltip>
    )}
    {open && showFilter && (
      <Tooltip title="Filters">
        <FilterPanelTrigger
          render={
            <ToolbarButton
              aria-label="Filters"
              data-testid="datagrid-filter-button"
            />
          }
        >
          <FilterListIcon fontSize="small" />
        </FilterPanelTrigger>
      </Tooltip>
    )}
    {open && showExport && (
      <Tooltip title="Export CSV">
        <ExportCsv
          render={
            <ToolbarButton
              aria-label="Export CSV"
              data-testid="datagrid-export-button"
            />
          }
        >
          <FileDownloadIcon fontSize="small" />
        </ExportCsv>
      </Tooltip>
    )}
    {open && children}
    {open && showQuickFilter && (
      <Box
        sx={{
          flexBasis: { xs: "100%", sm: "auto" },
          order: { xs: 1, sm: 0 },
          minWidth: 0,
        }}
      >
        <QuickFilter data-testid={quickFilterTestId}>
          <QuickFilterControl
            render={({ ref, ...controlProps }: any) => (
              <TextField
                {...controlProps}
                inputRef={ref}
                size="small"
                placeholder="Search…"
                aria-label="Search"
                sx={{ width: { xs: "100%", sm: "auto" } }}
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
            )}
          />
        </QuickFilter>
      </Box>
    )}
    {onClose && (
      <Tooltip title="Close">
        <ToolbarButton
          aria-label="Close"
          data-testid={closeTestId}
          onClick={onClose}
        >
          <CloseIcon fontSize="small" />
        </ToolbarButton>
      </Tooltip>
    )}
  </WrappingToolbar>
);

export default StyledDataGrid;
