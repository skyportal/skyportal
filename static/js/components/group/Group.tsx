import { Suspense, lazy, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import useTabParam from "../../hooks/useTabParam";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Typography from "@mui/material/Typography";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import Paper from "@mui/material/Paper";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import LogoutIcon from "@mui/icons-material/Logout";

import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import Spinner from "../Spinner";
import { FULL_PAGE_HEIGHT } from "../StyledDataGrid";

import GroupUsers from "./GroupUsers";
import GroupAddMembers from "./GroupAddMembers";
import GroupShareData from "./GroupShareData";
import GroupAdmissionRequestsManagement from "./GroupAdmissionRequestsManagement";
import GroupFiltersStreams from "./GroupFiltersStreams";
import GroupSources from "./GroupSources";
import GroupAnomalyQueues from "./GroupAnomalyQueues";
import GroupSettingsForm from "./GroupSettingsForm";
import GroupSyncLinks from "./GroupSyncLinks";
import ReportDialog from "../sharing_service/ReportDialog";

import { useGetProfileQuery } from "../../ducks/profile";
import { useGetGroupQuery } from "../../ducks/group";
import { useGetGroupAdmissionRequestsQuery } from "../../ducks/groupAdmissionRequests";
import {
  useDeleteGroupMutation,
  useDeleteGroupUserMutation,
} from "../../ducks/groups";
import { useGetStreamsQuery } from "../../ducks/streams";
import { useGetConfigQuery } from "../../ducks/config";

const CandidateList = lazy(() => import("../candidate/CandidateList"));

const Group = () => {
  const [deleteGroup, { isLoading: isDeleting, isSuccess: isDeleted }] =
    useDeleteGroupMutation();
  const [deleteGroupUser, { isLoading: isLeaving, isSuccess: hasLeft }] =
    useDeleteGroupUserMutation();
  const navigate = useNavigate();
  const { id } = useParams();
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [confirmLeaveOpen, setConfirmLeaveOpen] = useState(false);

  const { data: group, error: groupError } = useGetGroupQuery(id as string, {
    skip: !id || isDeleting || isDeleted || isLeaving || hasLeft,
  });
  const { data: currentUser } = useGetProfileQuery();
  const { data: config } = useGetConfigQuery();
  const { error: streamsError } = useGetStreamsQuery();

  const isAdmin = (aUser: any) =>
    group?.["users"]?.some((u: any) => u.id === aUser.id && u.admin) ||
    aUser.permissions?.includes("System admin") ||
    aUser.permissions?.includes("Manage groups");
  const canManage = currentUser != null && isAdmin(currentUser);
  const canSync =
    currentUser != null &&
    (group?.["users"]?.some((u: any) => u.id === currentUser.id && u.admin) ||
      currentUser.permissions?.includes("System admin"));
  const canShareData =
    canSync &&
    (currentUser.permissions?.includes("System admin") ||
      currentUser.permissions?.includes("Upload data"));
  const { data: admissionRequests } = useGetGroupAdmissionRequestsQuery(
    group?.id as number,
    { skip: !canManage || !group?.auto_accept_requests },
  );
  const showAdmissions =
    canManage &&
    (!group?.auto_accept_requests ||
      admissionRequests?.some((r: any) => r.status === "pending"));
  const groupUsers: any[] = group?.["users"] ?? [];
  const membership =
    currentUser != null
      ? groupUsers.find((u) => u.id === currentUser.id)
      : undefined;
  const canScan = membership != null && !group?.["single_user_group"];
  const tabNames = [
    "members",
    ...(showAdmissions ? ["admissions"] : []),
    "sources",
    ...(canScan ? ["candidates"] : []),
    "filters",
    ...(canSync ? ["sync_links"] : []),
    ...(canManage ? ["settings"] : []),
  ];
  const [tab, setTab] = useTabParam(tabNames);
  const tabName = tabNames[tab];

  if (groupError) return (groupError as any)?.error ?? "Failed to load group";
  if (streamsError)
    return (streamsError as any)?.error ?? "Failed to load streams";
  if (group == null || currentUser == null) return <Spinner />;

  const groupID = group["id"] as number;

  const handleDeleteGroup = async () => {
    const { error } = await deleteGroup(groupID);
    if (!error) navigate("/groups");
  };

  const canLeave = canScan && group["name"] !== config?.["publicGroupName"];
  const isLastAdmin =
    membership?.admin && groupUsers.filter((u) => u.admin).length === 1;

  const handleLeaveGroup = async () => {
    setConfirmLeaveOpen(false);
    const { error } = await deleteGroupUser({
      userID: currentUser.id,
      group_id: groupID,
    });
    if (!error) navigate("/groups");
  };

  return (
    <Box
      sx={
        tabName === "members"
          ? {
              height: FULL_PAGE_HEIGHT,
              display: "flex",
              flexDirection: "column",
            }
          : {}
      }
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
        }}
      >
        <Box sx={{ py: 0.5 }}>
          <Typography
            variant="overline"
            sx={{
              color: "text.secondary",
              lineHeight: 1.5,
              letterSpacing: 1.2,
            }}
          >
            Group
          </Typography>
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              gap: 1,
              flexWrap: "wrap",
            }}
          >
            <Typography variant="h5" sx={{ fontWeight: 600, lineHeight: 1.2 }}>
              {group["name"]}
            </Typography>
            {group["nickname"] && group["nickname"] !== group["name"] && (
              <Chip size="small" variant="outlined" label={group["nickname"]} />
            )}
          </Box>
          {group["description"] && (
            <Typography
              sx={{ color: "text.secondary", mt: 0.5, maxWidth: 720 }}
              data-testid="description"
            >
              {group["description"]}
            </Typography>
          )}
        </Box>
        {(canScan || canManage) && (
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, mr: 1 }}>
            {canScan && (
              <ReportDialog scope="group" resourceId={String(groupID)} />
            )}
            {canShareData && (
              <GroupShareData groupID={groupID} groupName={group["name"]} />
            )}
            {canManage && <GroupAddMembers groupID={groupID} />}
            {canLeave && (
              <Tooltip
                title={
                  isLastAdmin
                    ? "Make another member admin before leaving"
                    : "Leave group"
                }
              >
                <span>
                  <IconButton
                    color="warning"
                    onClick={() => setConfirmLeaveOpen(true)}
                    disabled={isLastAdmin}
                    data-testid="leaveGroupButton"
                  >
                    <LogoutIcon />
                  </IconButton>
                </span>
              </Tooltip>
            )}
          </Box>
        )}
      </Box>
      <Tabs
        sx={{ borderBottom: 1, borderColor: "divider" }}
        value={tab}
        onChange={(_event, value) => setTab(value)}
      >
        <Tab label="Members" data-testid="tour-group-members" />
        {showAdmissions && <Tab label="Admissions" />}
        <Tab label="Sources" />
        {canScan && <Tab label="Candidates" data-testid="groupCandidatesTab" />}
        <Tab label="Streams and filters" data-testid="tour-group-filters" />
        {canSync && <Tab label="Sync with other groups" />}
        {canManage && <Tab label="Settings" />}
      </Tabs>
      {tabName === "members" && (
        <GroupUsers group={group} currentUser={currentUser} isAdmin={isAdmin} />
      )}
      {tabName === "admissions" && (
        <Box sx={{ p: 1.5 }}>
          <GroupAdmissionRequestsManagement groupID={groupID} />
        </Box>
      )}
      {/* key: remounts on group -> group navigation to reset queries and table state */}
      {tabName === "sources" && (
        <GroupSources key={id} route={{ id: id as string }} />
      )}
      {tabName === "candidates" && canScan && (
        <Box sx={{ p: 1.5 }}>
          <Suspense fallback={<Spinner />}>
            <CandidateList key={groupID} defaultGroupIDs={[groupID]} embedded />
          </Suspense>
        </Box>
      )}
      {tabName === "filters" && (
        <GroupFiltersStreams
          group={group}
          currentUser={currentUser}
          isAdmin={isAdmin}
        />
      )}
      {tabName === "sync_links" && canSync && (
        <GroupSyncLinks groupID={groupID} />
      )}
      {tabName === "settings" && (
        <Box
          sx={{
            p: 2,
            maxWidth: 640,
            display: "flex",
            flexDirection: "column",
            gap: 3,
          }}
        >
          <GroupSettingsForm key={groupID} group={group} />
          {canSync && <GroupAnomalyQueues groupId={Number(id)} />}
          <Paper
            variant="outlined"
            sx={{
              p: 2,
              borderColor: "error.main",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 2,
            }}
          >
            <Box>
              <Typography variant="subtitle1" sx={{ fontWeight: "bold" }}>
                Delete group
              </Typography>
              <Typography variant="body2" sx={{ color: "warning.dark" }}>
                Deletes the group and its filters.
              </Typography>
            </Box>
            <Button
              variant="outlined"
              color="error"
              onClick={() => setConfirmDeleteOpen(true)}
              data-testid="deleteGroupButton"
            >
              Delete
            </Button>
          </Paper>
        </Box>
      )}
      <ConfirmDeletionDialog
        deleteFunction={handleDeleteGroup}
        dialogOpen={confirmDeleteOpen}
        closeDialog={() => setConfirmDeleteOpen(false)}
        resourceName="Group"
        message={
          <>
            Are you sure you want to delete this Group?
            <Typography
              variant="caption"
              sx={{ display: "block", color: "warning.dark" }}
            >
              (This will delete the group and all of its filters. All source
              data will be transferred to the Sitewide group.)
            </Typography>
          </>
        }
      />
      <ConfirmDeletionDialog
        deleteFunction={handleLeaveGroup}
        dialogOpen={confirmLeaveOpen}
        closeDialog={() => setConfirmLeaveOpen(false)}
        resourceName="membership"
        title="Leave group?"
        message="You will lose access to this group's sources and filters."
      />
    </Box>
  );
};

export default Group;
