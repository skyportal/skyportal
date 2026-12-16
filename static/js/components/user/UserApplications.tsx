import { useState } from "react";
import Box from "@mui/material/Box";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import FormControl from "@mui/material/FormControl";
import IconButton from "@mui/material/IconButton";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Select from "@mui/material/Select";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import AddIcon from "@mui/icons-material/Add";
import DeleteIcon from "@mui/icons-material/DeleteOutlineOutlined";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import { capitalize, userLabel } from "../../utils/format";
import { useGetConfigQuery } from "../../ducks/config";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useHasPermission } from "../../ducks/profile";
import { useGetStreamsQuery } from "../../ducks/streams";
import {
  UserApplication,
  useDecideUserApplicationMutation,
  useDeleteUserApplicationMutation,
  useGetUserApplicationsQuery,
} from "../../ducks/userApplications";
import SearchableValueSelect from "../SearchableValueSelect";
import UserInvitations from "./UserInvitations";

type Decision = "endorsed" | "declined";
const TABS: UserApplication["status"][] = ["pending", "endorsed", "declined"];
const ROLES = ["Super admin", "Full user", "View only"] as const;

const applicantName = (application: UserApplication) =>
  `${application.first_name} ${application.last_name}`;

const endorserName = (application: UserApplication) =>
  application.endorser
    ? userLabel(application.endorser, true)
    : (application.endorser_email ?? "");

const formatDate = (value: string | null) =>
  (value ?? "").slice(0, 16).replace("T", " ");

const textCell = ({ value }: { value: string | null }) =>
  value ? (
    <Tooltip title={value}>
      <span>{value}</span>
    </Tooltip>
  ) : null;

const APPLICANT_COLUMNS = [
  {
    field: "applicant",
    headerName: "Applicant",
    flex: 1,
    minWidth: 150,
    sortable: false,
    valueGetter: (_value: any, row: UserApplication) => applicantName(row),
  },
  { field: "contact_email", headerName: "Email", flex: 1, minWidth: 180 },
  {
    field: "affiliation",
    headerName: "Affiliation",
    flex: 1,
    minWidth: 130,
    renderCell: textCell,
  },
];

const ENDORSER_COLUMN = {
  field: "endorser",
  headerName: "Endorser named",
  flex: 1,
  minWidth: 150,
  sortable: false,
  valueGetter: (_value: any, row: UserApplication) => endorserName(row),
};

const STATEMENT_COLUMN = {
  field: "statement",
  headerName: "Stated reason",
  flex: 1.5,
  minWidth: 160,
  renderCell: textCell,
};

const DECIDED_COLUMNS = [
  {
    field: "endorsed_by",
    headerName: "Decided by",
    flex: 1,
    minWidth: 150,
    sortable: false,
    valueGetter: (_value: any, row: UserApplication) =>
      row.endorsed_by ? userLabel(row.endorsed_by, true) : "",
  },
  {
    field: "decided_at",
    headerName: "Decided",
    flex: 1,
    minWidth: 140,
    valueGetter: formatDate,
  },
];

const COLUMNS_BY_STATUS = {
  pending: [
    ...APPLICANT_COLUMNS,
    ENDORSER_COLUMN,
    STATEMENT_COLUMN,
    {
      field: "created_at",
      headerName: "Applied",
      flex: 1,
      minWidth: 120,
      valueGetter: formatDate,
    },
  ],
  endorsed: [
    ...APPLICANT_COLUMNS,
    ENDORSER_COLUMN,
    STATEMENT_COLUMN,
    ...DECIDED_COLUMNS,
  ],
  declined: [
    ...APPLICANT_COLUMNS,
    STATEMENT_COLUMN,
    {
      field: "decline_reason",
      headerName: "Decline reason",
      flex: 1.5,
      minWidth: 170,
      renderCell: textCell,
    },
    ...DECIDED_COLUMNS,
  ],
};

const ACTIONS_WIDTH = { pending: 230, endorsed: 60, declined: 150 };

const groupStreams = (group: any): any[] => group?.streams ?? [];

const DecisionDialog = ({
  application,
  decision,
  onClose,
}: {
  application: UserApplication;
  decision: Decision;
  onClose: () => void;
}) => {
  const dispatch = useAppDispatch();
  const [decide] = useDecideUserApplicationMutation();
  const myStreams = useGetStreamsQuery().data ?? [];
  const { publicGroupName } = (useGetConfigQuery().data as any) ?? {};
  const userGroups = useGetGroupsQuery().data?.user ?? [];
  const myGroups = userGroups.filter(
    (group: any) => !group.single_user_group && group.name !== publicGroupName,
  );
  const publicStreamIDs: number[] = groupStreams(
    userGroups.find((group) => group.name === publicGroupName),
  ).map((stream) => stream.id);
  const roles = useHasPermission("System admin")
    ? ROLES
    : ROLES.filter((option) => option !== "Super admin");
  const [pickedStreamIDs, setPickedStreamIDs] = useState<number[] | null>(null);
  const streamIDs = pickedStreamIDs ?? publicStreamIDs;
  const [groupIDs, setGroupIDs] = useState<number[]>([]);
  const [role, setRole] = useState<(typeof ROLES)[number]>("Full user");
  const [reason, setReason] = useState("");

  const endorsing = decision === "endorsed";
  const action = endorsing ? "Endorse" : "Decline";

  const availableGroups = myGroups.filter((group: any) =>
    groupStreams(group).every((stream: any) => streamIDs.includes(stream.id)),
  );

  const chooseStreams = (selected: number[]) => {
    setPickedStreamIDs(selected);
    setGroupIDs((picked) =>
      picked.filter((id) =>
        groupStreams(myGroups.find((group: any) => group.id === id)).every(
          (stream: any) => selected.includes(stream.id),
        ),
      ),
    );
  };

  const submit = async () => {
    const result = await decide({
      applicationID: application.id,
      payload: endorsing
        ? { status: decision, streamIDs, groupIDs, role }
        : { status: decision, declineReason: reason || undefined },
    });
    if ("error" in result) return;
    dispatch(
      showNotification(
        endorsing
          ? `Endorsed ${applicantName(application)}, and emailed an invitation to ${application.contact_email}.`
          : "Application declined.",
      ),
    );
    onClose();
  };

  const summary = {
    Email: application.contact_email,
    Affiliation: application.affiliation,
    "Endorser named": endorserName(application),
    "Stated reason": application.statement,
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle>{`${action} ${applicantName(application)}?`}</DialogTitle>
      <DialogContent>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2, pt: 1 }}>
          <Paper
            variant="outlined"
            sx={{
              p: 1.5,
              display: "flex",
              flexDirection: "column",
              gap: 0.5,
              backgroundColor: "action.hover",
            }}
          >
            {Object.entries(summary)
              .filter(([, value]) => value)
              .map(([label, value]) => (
                <Typography key={label} variant="body2">
                  <b>{`${label}: `}</b>
                  {value}
                </Typography>
              ))}
          </Paper>
          {endorsing ? (
            <>
              <FormControl fullWidth>
                <InputLabel id="endorseRoleLabel">User role</InputLabel>
                <Select
                  labelId="endorseRoleLabel"
                  label="User role"
                  value={role}
                  onChange={(event) => setRole(event.target.value)}
                >
                  {roles.map((option) => (
                    <MenuItem key={option} value={option}>
                      {option}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
              <SearchableValueSelect
                id="endorseStreams"
                label="Streams"
                multiple
                options={myStreams}
                value={streamIDs}
                onChange={chooseStreams}
                fullWidth
              />
              <SearchableValueSelect
                id="endorseGroups"
                label="Groups"
                multiple
                options={availableGroups}
                value={groupIDs}
                onChange={setGroupIDs}
                fullWidth
              />
              <DialogContentText variant="body2">
                {`An invitation will be emailed to ${application.contact_email}. You can only grant streams you have yourself, and groups you belong to that those streams cover.`}
                {publicGroupName &&
                  ` They always join ${publicGroupName} and get its streams.`}
              </DialogContentText>
            </>
          ) : (
            <>
              <TextField
                fullWidth
                multiline
                rows={3}
                label="Reason (optional)"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
              <DialogContentText variant="body2">
                The applicant is not notified. The reason is recorded for other
                endorsers.
              </DialogContentText>
            </>
          )}
        </Box>
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose}>Cancel</Button>
        <Button primary={endorsing} secondary={!endorsing} onClick={submit}>
          {action}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

const UserApplications = () => {
  const config = useGetConfigQuery().data as any;
  const { canDecideUserApplications, canManageInvitations } = config ?? {};
  const tabs: string[] = [
    ...(canDecideUserApplications ? TABS : []),
    ...(canManageInvitations ? ["invitations"] : []),
  ];
  const [selectedTab, setSelectedTab] = useState<string | null>(null);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [fetchParams, setFetchParams] = useState({
    pageNumber: 1,
    numPerPage: 25,
  });
  const tab = selectedTab ?? tabs[0];
  const showInvitations = tab === "invitations";
  const status = (
    showInvitations ? "pending" : tab
  ) as UserApplication["status"];
  const { data } = useGetUserApplicationsQuery(
    { status, ...fetchParams },
    { skip: !canDecideUserApplications || showInvitations },
  );
  const [deleteApplication] = useDeleteUserApplicationMutation();
  const [deciding, setDeciding] = useState<{
    application: UserApplication;
    decision: Decision;
  } | null>(null);
  const [deleting, setDeleting] = useState<UserApplication | null>(null);

  if (!config) return null;
  if (!tabs.length)
    return (
      <Typography variant="body2" color="textSecondary">
        You do not have permission to act on account applications, or they are
        not enabled on this instance.
      </Typography>
    );

  const applications = data?.applications ?? [];

  const openDecision =
    (application: UserApplication, decision: Decision) => () =>
      setDeciding({ application, decision });

  const columns = [
    ...COLUMNS_BY_STATUS[status],
    {
      field: "actions",
      headerName: " ",
      minWidth: ACTIONS_WIDTH[status],
      sortable: false,
      filterable: false,
      disableExport: true,
      renderCell: ({ row }: { row: UserApplication }) => (
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 1,
            height: "100%",
          }}
        >
          {row.status !== "endorsed" && (
            <Button
              primary
              size="small"
              onClick={openDecision(row, "endorsed")}
            >
              Endorse
            </Button>
          )}
          {row.status === "pending" && (
            <Button
              secondary
              size="small"
              onClick={openDecision(row, "declined")}
            >
              Decline
            </Button>
          )}
          <Tooltip title="Delete application">
            <IconButton
              size="small"
              color="error"
              onClick={() => setDeleting(row)}
            >
              <DeleteIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        </Box>
      ),
    },
  ];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Box>
        <Typography variant="h5">Account applications</Typography>
        {canDecideUserApplications && (
          <Typography variant="body2" color="textSecondary">
            People applying for an account name an existing user to vouch for
            them. Endorsing one emails the applicant an invitation.
          </Typography>
        )}
      </Box>
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          borderBottom: 1,
          borderColor: "divider",
        }}
      >
        <Tabs
          value={tab}
          onChange={(_event, value) => {
            setSelectedTab(value);
            setFetchParams({ ...fetchParams, pageNumber: 1 });
          }}
        >
          {tabs.map((option) => (
            <Tab key={option} value={option} label={capitalize(option)} />
          ))}
        </Tabs>
        {canManageInvitations && (
          <Button
            primary
            size="small"
            endIcon={<AddIcon />}
            data-testid="inviteUsersButton"
            onClick={() => {
              setSelectedTab("invitations");
              setInviteOpen(true);
            }}
          >
            Invite
          </Button>
        )}
      </Box>
      {showInvitations ? (
        <UserInvitations
          inviteOpen={inviteOpen}
          onCloseInvite={() => setInviteOpen(false)}
        />
      ) : data && applications.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 4, textAlign: "center" }}>
          <Typography variant="body2" color="textSecondary">
            {`No ${status} applications.`}
          </Typography>
        </Paper>
      ) : (
        <StyledDataGrid
          autoHeight
          rows={applications}
          columns={columns}
          getRowId={(row: UserApplication) => row.id}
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
          showToolbar
          slots={{ toolbar: DataGridToolbar }}
        />
      )}
      {deciding && (
        <DecisionDialog
          application={deciding.application}
          decision={deciding.decision}
          onClose={() => setDeciding(null)}
        />
      )}
      <ConfirmDeletionDialog
        dialogOpen={Boolean(deleting)}
        closeDialog={() => setDeleting(null)}
        deleteFunction={() => {
          if (deleting) deleteApplication(deleting.id);
          setDeleting(null);
        }}
        resourceName={
          deleting ? `application from ${applicantName(deleting)}` : ""
        }
      />
    </Box>
  );
};

export default UserApplications;
