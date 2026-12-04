import { KeyboardEvent, ReactNode, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import CloseIcon from "@mui/icons-material/Close";
import GroupsOutlinedIcon from "@mui/icons-material/GroupsOutlined";
import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown";
import PersonOutlineIcon from "@mui/icons-material/PersonOutlined";
import SearchIcon from "@mui/icons-material/Search";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import InputBase from "@mui/material/InputBase";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import MenuItem from "@mui/material/MenuItem";
import MenuList from "@mui/material/MenuList";
import Paper from "@mui/material/Paper";
import Popover from "@mui/material/Popover";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Typography from "@mui/material/Typography";
import { makeStyles } from "tss-react/mui";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../types/hooks";
import Button from "./Button";
import StyledDataGrid from "./StyledDataGrid";
import {
  DataAccessRequest,
  useAnswerDataAccessRequestMutation,
  useGetDataAccessRequestsQuery,
  useWithdrawDataAccessRequestMutation,
} from "../ducks/dataAccessRequests";

const useStyles = makeStyles()((theme) => ({
  root: { width: "100%" },
  section: { padding: theme.spacing(1) },
}));

const SEARCH_THRESHOLD = 6;

// The keyboard and the pointer move one highlight, so only the active row is shaded.
const itemSx = {
  borderRadius: 1,
  mx: 0.5,
  "&:hover": { bgcolor: "transparent" },
  "&.Mui-selected, &.Mui-selected:hover": { bgcolor: "action.hover" },
};

const RespondMenu = ({
  request,
  onAnswer,
}: {
  request: DataAccessRequest;
  onAnswer: (status: "accepted" | "declined", groupID?: number) => void;
}) => {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const itemRefs = useRef<Record<string, HTMLLIElement | null>>({});

  const close = () => {
    setAnchor(null);
    setQuery("");
    setActive(0);
  };
  const choose = (status: "accepted" | "declined", groupID?: number) => {
    close();
    onAnswer(status, groupID);
  };
  const groups = [...request.shareable_groups].sort((a, b) =>
    a.name.localeCompare(b.name),
  );
  const matches = (text: string) =>
    groups.filter((group) =>
      group.name.toLowerCase().includes(text.trim().toLowerCase()),
    );
  const matching = matches(query);
  const options = [
    { key: "requester", select: () => choose("accepted") },
    ...matching.map((group) => ({
      key: `group${group.id}`,
      select: () => choose("accepted", group.id),
    })),
    { key: "decline", select: () => choose("declined") },
  ];
  const activeKey = options[active]?.key;

  useEffect(() => {
    if (activeKey)
      itemRefs.current[activeKey]?.scrollIntoView({ block: "nearest" });
  }, [activeKey]);

  const search = (value: string) => {
    setQuery(value);
    // Highlight the first matching group; with no match, Enter does nothing.
    if (!value.trim()) setActive(0);
    else setActive(matches(value).length ? 1 : -1);
  };

  const onKeyDown = (event: KeyboardEvent) => {
    // A focused menu item handles its own keys.
    if ((event.target as HTMLElement).getAttribute("role") === "menuitem")
      return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => Math.min(index + 1, options.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (
      event.key === "Enter" &&
      !event.nativeEvent.isComposing &&
      options[active]
    ) {
      event.preventDefault();
      options[active]?.select();
    }
  };

  const item = (
    key: string,
    index: number,
    extra: { sx?: any; [prop: string]: any },
    children: ReactNode,
  ) => (
    <MenuItem
      key={key}
      ref={(element: HTMLLIElement | null) => {
        itemRefs.current[key] = element;
      }}
      selected={active === index}
      // Not onMouseEnter: scrolling the list under a resting pointer would steal the highlight.
      onMouseMove={() => active !== index && setActive(index)}
      onClick={() => options[index]?.select()}
      {...extra}
      sx={[itemSx, extra.sx ?? {}]}
    >
      {children}
    </MenuItem>
  );

  return (
    <>
      <Button
        variant="outlined"
        size="small"
        endIcon={
          <KeyboardArrowDownIcon
            sx={{
              transition: "transform 150ms",
              transform: anchor ? "rotate(180deg)" : "none",
            }}
          />
        }
        onClick={(event: any) => setAnchor(event.currentTarget)}
        sx={{ textTransform: "none", borderRadius: 2, fontWeight: 600 }}
        data-testid={`respondDataRequestButton${request.id}`}
      >
        Share with
      </Button>
      <Popover
        anchorEl={anchor}
        open={!!anchor}
        onClose={close}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: {
            elevation: 0,
            onKeyDown,
            sx: {
              width: 280,
              mt: 0.5,
              py: 0.5,
              borderRadius: 2,
              border: 1,
              borderColor: "divider",
              boxShadow: "0 8px 24px rgba(0, 0, 0, 0.12)",
            },
          },
        }}
      >
        {groups.length > SEARCH_THRESHOLD && (
          <>
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                gap: 1.5,
                px: 2,
                py: 0.5,
                color: "text.secondary",
              }}
            >
              <SearchIcon fontSize="small" />
              <InputBase
                autoFocus
                fullWidth
                placeholder="Search groups"
                value={query}
                onChange={(event) => search(event.target.value)}
                inputProps={{ "aria-label": "Search groups" }}
                sx={{ fontSize: "0.875rem" }}
                data-testid={`shareGroupSearch${request.id}`}
              />
            </Box>
            <Divider sx={{ mb: 0.5 }} />
          </>
        )}
        <MenuList dense disablePadding>
          {item(
            "requester",
            0,
            {
              title: request.requester.username,
              "data-testid": `acceptDataRequestButton${request.id}`,
            },
            <>
              <ListItemIcon>
                <PersonOutlineIcon fontSize="small" />
              </ListItemIcon>
              <ListItemText
                primary={request.requester.username}
                slotProps={{ primary: { noWrap: true } }}
              />
            </>,
          )}
        </MenuList>
        {groups.length > 0 && (
          // Only the groups scroll; the requester and Decline stay in view.
          <MenuList
            dense
            disablePadding
            sx={{ maxHeight: 8 * 36, overflowY: "auto" }}
          >
            {matching.map((group, index) =>
              item(
                `group${group.id}`,
                index + 1,
                {
                  title: group.name,
                  "data-testid": `acceptDataRequestButton${request.id}_${group.id}`,
                },
                <>
                  <ListItemIcon>
                    <GroupsOutlinedIcon fontSize="small" />
                  </ListItemIcon>
                  <ListItemText
                    primary={group.name}
                    slotProps={{ primary: { noWrap: true } }}
                  />
                </>,
              ),
            )}
            {matching.length === 0 && (
              <MenuItem disabled sx={itemSx}>
                <ListItemText inset primary="No matching group" />
              </MenuItem>
            )}
          </MenuList>
        )}
        <Divider sx={{ my: 0.5 }} />
        <MenuList dense disablePadding>
          {item(
            "decline",
            options.length - 1,
            {
              sx: { color: "error.main" },
              "data-testid": `declineDataRequestButton${request.id}`,
            },
            <>
              <ListItemIcon sx={{ color: "inherit" }}>
                <CloseIcon fontSize="small" />
              </ListItemIcon>
              <ListItemText primary="Decline" />
            </>,
          )}
        </MenuList>
      </Popover>
    </>
  );
};

const describe = (request: DataAccessRequest) =>
  request.data_type === "photometry"
    ? `photometry in ${request.filter}`
    : `spectrum ${request.spectrum_id}`;

const statusColor = (status: string) => {
  if (status === "accepted") return "success";
  if (status === "pending") return "warning";
  return "error";
};

const renderSource = (params: any) => (
  <Link to={`/source/${params.row.obj_id}`} role="link">
    {params.row.obj_id}
  </Link>
);

const renderStatus = (params: any) => (
  <Chip
    size="small"
    variant="outlined"
    label={params.row.status}
    color={statusColor(params.row.status) as any}
  />
);

const BASE_COLUMNS: any[] = [
  {
    field: "obj_id",
    headerName: "Source",
    flex: 1,
    minWidth: 130,
    renderCell: renderSource,
  },
  {
    field: "dataset",
    headerName: "Dataset",
    flex: 1,
    minWidth: 160,
    sortable: false,
    valueGetter: (_value: any, row: any) => describe(row),
  },
  {
    field: "message",
    headerName: "Note",
    flex: 1.5,
    minWidth: 180,
    sortable: false,
  },
  {
    field: "created_at",
    headerName: "Asked",
    flex: 1,
    minWidth: 170,
  },
];

const RequestGrid = ({
  direction,
  renderActions,
  counterparty,
  emptyMessage,
}: {
  direction: "incoming" | "outgoing";
  renderActions: (params: any) => ReactNode;
  counterparty: { field: string; headerName: string };
  emptyMessage: string;
}) => {
  const { classes } = useStyles();
  const [fetchParams, setFetchParams] = useState({
    pageNumber: 1,
    numPerPage: 25,
  });
  const { data } = useGetDataAccessRequestsQuery({ direction, ...fetchParams });
  const requests = data?.requests ?? [];

  const columns: any[] = [
    ...BASE_COLUMNS.slice(0, 2),
    {
      field: counterparty.field,
      headerName: counterparty.headerName,
      flex: 1,
      minWidth: 140,
      sortable: false,
      valueGetter: (_value: any, row: any) => row[counterparty.field]?.username,
    },
    ...BASE_COLUMNS.slice(2),
    {
      field: "status",
      headerName: "Status",
      flex: 0.6,
      minWidth: 110,
      display: "flex",
      renderCell: renderStatus,
    },
    {
      field: "actions",
      headerName: " ",
      minWidth: 150,
      display: "flex",
      filterable: false,
      sortable: false,
      renderCell: renderActions,
    },
  ];

  if (data && requests.length === 0 && fetchParams.pageNumber === 1) {
    return (
      <Typography variant="body2" color="textSecondary">
        {emptyMessage}
      </Typography>
    );
  }

  return (
    <StyledDataGrid
      autoHeight
      rows={requests}
      columns={columns}
      getRowId={(row: any) => row.id}
      paginationMode="server"
      rowCount={data?.totalMatches ?? 0}
      paginationModel={{
        page: fetchParams.pageNumber - 1,
        pageSize: fetchParams.numPerPage,
      }}
      onPaginationModelChange={(model: any) =>
        setFetchParams({
          pageNumber: model.page + 1,
          numPerPage: model.pageSize,
        })
      }
      className={classes.root}
      // Cells are one line tall; vertical padding pushes the text below center.
      sx={{ "& .MuiDataGrid-cell": { py: 0 } }}
    />
  );
};

const DataAccessRequestsPage = () => {
  const { classes } = useStyles();
  const dispatch = useAppDispatch();
  const [tabIndex, setTabIndex] = useState(0);
  const [answerRequest] = useAnswerDataAccessRequestMutation();
  const [withdrawRequest] = useWithdrawDataAccessRequestMutation();

  const answer = async (
    request: DataAccessRequest,
    status: "accepted" | "declined",
    groupID?: number,
  ) => {
    try {
      await answerRequest({
        id: request.id,
        status,
        groupID: groupID ?? null,
      }).unwrap();
      const group = request.shareable_groups.find(({ id }) => id === groupID);
      dispatch(
        showNotification(
          status === "accepted"
            ? `Shared ${describe(request)} with ${group?.name ?? request.requester.username}.`
            : "Request declined.",
        ),
      );
    } catch {
      // error notification handled by the base query
    }
  };

  const incomingActions = (params: any) => {
    const request = params.row as DataAccessRequest;
    if (request.status !== "pending") return null;
    return (
      <RespondMenu
        request={request}
        onAnswer={(status, groupID) => answer(request, status, groupID)}
      />
    );
  };

  const outgoingActions = (params: any) => {
    const request = params.row as DataAccessRequest;
    if (request.status !== "pending") return null;
    return (
      <Button
        variant="outlined"
        size="small"
        onClick={() => withdrawRequest(request.id)}
        data-testid={`withdrawDataRequestButton${request.id}`}
      >
        Withdraw
      </Button>
    );
  };

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Tabs
        value={tabIndex}
        onChange={(_event, value) => setTabIndex(value)}
        sx={{ borderBottom: 1, borderColor: "divider" }}
      >
        <Tab label="Asked of you" />
        <Tab label="You asked for" />
      </Tabs>
      <Paper className={classes.section}>
        {tabIndex === 0 ? (
          <RequestGrid
            direction="incoming"
            counterparty={{ field: "requester", headerName: "Requested by" }}
            renderActions={incomingActions}
            emptyMessage="Nobody has asked you for data."
          />
        ) : (
          <RequestGrid
            direction="outgoing"
            counterparty={{ field: "owner", headerName: "Owner" }}
            renderActions={outgoingActions}
            emptyMessage="You have not asked anyone for data. Restricted data on a source is listed on its page."
          />
        )}
      </Paper>
    </Box>
  );
};

export default DataAccessRequestsPage;
