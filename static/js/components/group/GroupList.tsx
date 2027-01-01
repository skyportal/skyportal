import { ReactNode, useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import Box from "@mui/material/Box";
import MuiLink from "@mui/material/Link";
import Tooltip from "@mui/material/Tooltip";
import CircularProgress from "@mui/material/CircularProgress";
import CloseIcon from "@mui/icons-material/Close";
import LogoutIcon from "@mui/icons-material/Logout";
import IconButton from "@mui/material/IconButton";
import TextField from "@mui/material/TextField";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetProfileQuery } from "../../ducks/profile";
import { useGetConfigQuery } from "../../ducks/config";
import { useLazyGetGroupQuery } from "../../ducks/group";
import { useDeleteGroupUserMutation } from "../../ducks/groups";
import {
  useRequestGroupAdmissionMutation,
  useDeleteAdmissionRequestMutation,
} from "../../ducks/groupAdmissionRequests";
import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import StyledDataGrid, {
  DataGridToolbar,
  FULL_PAGE_HEIGHT,
} from "../StyledDataGrid";
import { Group } from "../../types";
import WidgetCard, { muted } from "../widget/WidgetCard";

const GroupListToolbar = ({ title, children }: any) => (
  <DataGridToolbar title={title} showExport={false}>
    {children}
  </DataGridToolbar>
);

interface GroupListProps {
  title?: string;
  groups?: Group[];
  variant?: "normal" | "widget";
  linkToGroupSources?: boolean;
  memberGroupIds?: number[];
  children?: ReactNode;
}

const GroupList = ({
  title = "",
  groups = [],
  variant = "normal",
  linkToGroupSources = false,
  memberGroupIds,
  children,
}: GroupListProps) => {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const [requestGroupAdmission, { isLoading: isRequesting }] =
    useRequestGroupAdmissionMutation();
  const [deleteAdmissionRequest] = useDeleteAdmissionRequestMutation();
  const [requestingGroup, setRequestingGroup] = useState<any>(null);
  const [fetchGroup] = useLazyGetGroupQuery();
  const [deleteGroupUser] = useDeleteGroupUserMutation();
  const [leavingGroup, setLeavingGroup] = useState<any>(null);
  const [reason, setReason] = useState("");
  const {
    id: currentUserID,
    streams: userStreams,
    permissions,
    groupAdmissionRequests,
  } = (useGetProfileQuery().data as any) ?? {};
  const { data: config } = useGetConfigQuery();

  if (!groups?.length) return null;
  const isSystemAdmin = (permissions ?? []).includes("System admin");
  const multiUserGroups = groups.filter(
    (group) =>
      !group.single_user_group &&
      (isSystemAdmin || group.name !== config?.["publicGroupName"]),
  );

  const getLink = (group: Group) =>
    linkToGroupSources ? `/group_sources/${group.id}` : `/group/${group.id}`;

  if (variant === "widget") {
    return (
      <WidgetCard title={title}>
        <Box component="nav" sx={{ display: "flex", flexDirection: "column" }}>
          {multiUserGroups.map((group) => (
            <MuiLink
              component={Link}
              to={getLink(group)}
              key={group.id}
              data-testid={`${title}-${group.name}`}
              variant="body2"
              color="inherit"
              noWrap
              sx={{
                py: 0.75,
                px: 1,
                mx: -1,
                borderRadius: 2,
                fontWeight: 500,
                "&:hover": { bgcolor: muted(0.05) },
              }}
            >
              {group.name}
            </MuiLink>
          ))}
        </Box>
      </WidgetCard>
    );
  }

  const isMember = (group: Group) =>
    !memberGroupIds || memberGroupIds.includes(group.id);
  if (currentUserID == null) return <CircularProgress />;

  const findRequest = (group: any, status: string) =>
    groupAdmissionRequests?.find(
      (request: any) =>
        request.group_id === group.id && request.status === status,
    );
  const userStreamIDs = new Set(
    (userStreams ?? []).map((stream: any) => stream.id),
  );

  const handleRequestAdmission = async (group: any, message?: string) => {
    const { error } = await requestGroupAdmission({
      userID: currentUserID,
      groupID: group.id,
      message,
    });
    if (error) return;
    dispatch(
      showNotification(
        group.auto_accept_requests
          ? "Successfully joined group."
          : "Successfully requested admission to group.",
      ),
    );
  };

  const renderAdmissionActions = (params: any) => {
    const group = params.row;
    if (isMember(group)) {
      return (
        memberGroupIds && (
          <Box
            sx={{ display: "flex", alignItems: "center", height: "100%" }}
            onClick={(event) => event.stopPropagation()}
          >
            <Tooltip title="Leave group">
              <IconButton
                color="warning"
                size="small"
                aria-label="Leave group"
                onClick={async () => {
                  const { data } = await fetchGroup(group.id);
                  const users: any[] = (data as any)?.users ?? [];
                  const isLastAdmin =
                    users.find((u) => u.id === currentUserID)?.admin &&
                    users.filter((u) => u.admin).length === 1;
                  if (isLastAdmin) {
                    dispatch(
                      showNotification(
                        "Make another member admin before leaving",
                        "error",
                      ),
                    );
                  } else {
                    setLeavingGroup(group);
                  }
                }}
              >
                <LogoutIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          </Box>
        )
      );
    }
    let label = group.auto_accept_requests ? "Join group" : "Request admission";
    let tooltip = "";
    let isDisable = false;
    const declined = findRequest(group, "declined");
    const pendingRequest = !declined && findRequest(group, "pending");

    if (declined) {
      tooltip = "This admission request has been declined.";
      label = "Admission request declined";
      isDisable = true;
    } else if (pendingRequest) {
      tooltip =
        "This admission is pending, you can delete this request by clicking on the cross";
      label = "Request pending...";
      isDisable = true;
    } else {
      const missingStreamNames = isSystemAdmin
        ? ""
        : (group.streams ?? [])
            .filter((stream: any) => !userStreamIDs.has(stream.id))
            .map((stream: any) => stream.name)
            .join(", ");
      if (missingStreamNames.length) {
        tooltip = `You need access to the following stream(s) to join this group: ${missingStreamNames}`;
        isDisable = true;
      }
    }
    return (
      <Tooltip title={tooltip}>
        <Box
          sx={{ display: "flex" }}
          onClick={(event) => event.stopPropagation()}
        >
          <Button
            secondary
            size="small"
            disabled={isDisable || isRequesting}
            onClick={() => {
              if (group.auto_accept_requests) {
                handleRequestAdmission(group);
              } else {
                setReason("");
                setRequestingGroup(group);
              }
            }}
            data-testid={`requestAdmissionButton${group.id}`}
          >
            {label}
          </Button>
          {pendingRequest && (
            <IconButton
              color="error"
              size="small"
              aria-label="Cancel admission request"
              onClick={() => deleteAdmissionRequest(pendingRequest.id)}
              data-testid={`deleteAdmissionRequestButton${group.id}`}
            >
              <CloseIcon />
            </IconButton>
          )}
        </Box>
      </Tooltip>
    );
  };

  const canOpen = (group: Group) => isMember(group) || isSystemAdmin;

  const columns = [
    {
      field: "name",
      headerName: "Name",
      flex: 1,
      minWidth: 120,
      renderCell: ({ row }: any) =>
        canOpen(row) ? (
          <MuiLink
            component={Link}
            to={getLink(row)}
            underline="hover"
            onClick={(event) => event.stopPropagation()}
          >
            {row.name}
          </MuiLink>
        ) : (
          row.name
        ),
    },
    { field: "nickname", headerName: "Nickname", flex: 1, minWidth: 120 },
    { field: "id", headerName: "ID", width: 90, type: "number" as const },
    {
      field: "actions",
      headerName: "Actions",
      width: multiUserGroups.every(isMember) ? 90 : 240,
      sortable: false,
      renderCell: renderAdmissionActions,
    },
  ];

  const closeRequestDialog = () => setRequestingGroup(null);

  const submitRequest = async () => {
    await handleRequestAdmission(requestingGroup, reason.trim());
    closeRequestDialog();
  };

  return (
    <>
      <StyledDataGrid
        rows={multiUserGroups}
        columns={columns}
        initialState={{ columns: { columnVisibilityModel: { id: false } } }}
        showToolbar
        onRowClick={(params: any) =>
          canOpen(params.row) && navigate(getLink(params.row))
        }
        getRowClassName={(params: any) => (canOpen(params.row) ? "open" : "")}
        slots={{ toolbar: GroupListToolbar }}
        slotProps={{
          root: { "data-testid": "tour-groups-list" },
          toolbar: { title, children } as any,
        }}
        sx={{
          height: FULL_PAGE_HEIGHT,
          "& .open": { cursor: "pointer" },
          "& .MuiDataGrid-toolbar": { flex: "none", flexWrap: "wrap" },
        }}
      />
      <Dialog
        fullWidth
        maxWidth="sm"
        open={requestingGroup != null}
        onClose={closeRequestDialog}
      >
        <DialogTitle>Join {requestingGroup?.name}</DialogTitle>
        <DialogContent>
          <TextField
            autoFocus
            fullWidth
            multiline
            minRows={3}
            label="Why do you want to join?"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            slotProps={{ htmlInput: { maxLength: 2000 } }}
            sx={{ mt: 1 }}
          />
        </DialogContent>
        <DialogActions>
          <Button secondary onClick={closeRequestDialog}>
            Cancel
          </Button>
          <Button
            primary
            disabled={!reason.trim() || isRequesting}
            onClick={submitRequest}
            data-testid="submitAdmissionRequestButton"
          >
            Send request
          </Button>
        </DialogActions>
      </Dialog>
      <ConfirmDeletionDialog
        deleteFunction={async () => {
          const group = leavingGroup;
          setLeavingGroup(null);
          const { error } = await deleteGroupUser({
            userID: currentUserID,
            group_id: group.id,
          });
          if (!error) dispatch(showNotification(`Left ${group.name}.`));
        }}
        dialogOpen={leavingGroup != null}
        closeDialog={() => setLeavingGroup(null)}
        resourceName="membership"
        title={`Leave ${leavingGroup?.name}?`}
        message="You will lose access to this group's sources and filters."
      />
    </>
  );
};

export default GroupList;
