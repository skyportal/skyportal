import { useMemo, useState } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import TextField from "@mui/material/TextField";
import MenuItem from "@mui/material/MenuItem";
import Checkbox from "@mui/material/Checkbox";
import ListItemText from "@mui/material/ListItemText";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import Select from "@mui/material/Select";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Divider from "@mui/material/Divider";
import DeleteIcon from "@mui/icons-material/Delete";
import CheckIcon from "@mui/icons-material/Check";
import CloseIcon from "@mui/icons-material/Close";
import AddIcon from "@mui/icons-material/Add";

import Button from "../Button";
import Spinner from "../Spinner";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";

import {
  useGetGroupSyncLinksQuery,
  useCreateGroupSyncLinkMutation,
  useDeleteGroupSyncLinkMutation,
  useAcceptGroupSyncLinkMutation,
  useRejectGroupSyncLinkMutation,
  GroupSyncLink,
  SyncDataType,
} from "../../ducks/group_sync_links";
import {
  useGetPeerInstancesQuery,
  useGetPeerGroupsQuery,
} from "../../ducks/peer_instances";

const DATA_TYPES: SyncDataType[] = [
  "saved_sources",
  "comments",
  "filters",
  "classifications",
  "photometry",
];

interface Props {
  groupID: number;
}

const GroupSyncLinks = ({ groupID }: Props) => {
  const dispatch = useAppDispatch();
  const { data: links, isLoading } = useGetGroupSyncLinksQuery(groupID);
  const { data: peers } = useGetPeerInstancesQuery();
  const [createLink] = useCreateGroupSyncLinkMutation();
  const [deleteLink] = useDeleteGroupSyncLinkMutation();
  const [acceptLink] = useAcceptGroupSyncLinkMutation();
  const [rejectLink] = useRejectGroupSyncLinkMutation();

  const [openNew, setOpenNew] = useState(false);
  const [toDelete, setToDelete] = useState<GroupSyncLink | null>(null);
  const [form, setForm] = useState<{
    peer_instance_id: number | "";
    partner_group_id: number | "";
    data_types: SyncDataType[];
    message: string;
  }>({
    peer_instance_id: "",
    partner_group_id: "",
    data_types: [...DATA_TYPES],
    message: "",
  });

  const { data: peerGroups } = useGetPeerGroupsQuery(
    typeof form.peer_instance_id === "number" ? form.peer_instance_id : 0,
    { skip: typeof form.peer_instance_id !== "number" },
  );

  const linkList: GroupSyncLink[] = useMemo(
    () =>
      Array.isArray(links) ? links.filter((l) => l.state !== "removed") : [],
    [links],
  );
  const outgoing = useMemo(
    () => linkList.filter((l) => l.direction === "outgoing"),
    [linkList],
  );
  const incoming = useMemo(
    () => linkList.filter((l) => l.direction === "incoming"),
    [linkList],
  );

  if (isLoading) return <Spinner />;

  const handleCreate = async () => {
    if (
      typeof form.peer_instance_id !== "number" ||
      typeof form.partner_group_id !== "number" ||
      form.data_types.length === 0
    ) {
      dispatch(
        showNotification(
          "Peer, partner group and data types are required.",
          "error",
        ),
      );
      return;
    }
    const chosen = (peerGroups || []).find(
      (g: any) => g.id === form.partner_group_id,
    );
    const result: any = await createLink({
      groupId: groupID,
      body: {
        peer_instance_id: form.peer_instance_id,
        partner_group_id: form.partner_group_id,
        partner_group_name: chosen?.name ?? null,
        data_types: form.data_types,
        message: form.message || null,
      },
    });
    if (result?.error) return;
    dispatch(
      showNotification("Link proposed. Waiting for the partner to accept."),
    );
    setOpenNew(false);
    setForm({
      peer_instance_id: "",
      partner_group_id: "",
      data_types: [...DATA_TYPES],
      message: "",
    });
  };

  const handleAccept = async (link: GroupSyncLink) => {
    const result: any = await acceptLink({ groupId: groupID, linkId: link.id });
    if (!result?.error) dispatch(showNotification("Link accepted."));
  };
  const handleReject = async (link: GroupSyncLink) => {
    const result: any = await rejectLink({ groupId: groupID, linkId: link.id });
    if (!result?.error) dispatch(showNotification("Link rejected."));
  };
  const handleDelete = async () => {
    if (!toDelete) return;
    const result: any = await deleteLink({
      groupId: groupID,
      linkId: toDelete.id,
    });
    if (!result?.error) dispatch(showNotification("Link removed."));
    setToDelete(null);
  };

  const renderLink = (link: GroupSyncLink) => (
    <Box
      key={link.id}
      sx={{
        border: 1,
        borderColor: "divider",
        borderRadius: 1,
        p: 1.5,
        mb: 1,
        display: "flex",
        alignItems: "center",
        gap: 2,
      }}
    >
      <Box sx={{ flex: 1 }}>
        <Typography variant="body1">
          {link.peer_instance_name ?? `peer #${link.peer_instance_id}`} ·{" "}
          {link.partner_group_name ?? `group #${link.partner_group_id}`}
        </Typography>
        {link.message && (
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ mt: 0.5, fontStyle: "italic" }}
          >
            “{link.message}”
          </Typography>
        )}
        <Box sx={{ display: "flex", gap: 0.5, mt: 0.5, flexWrap: "wrap" }}>
          <Chip
            label={link.state}
            size="small"
            color={
              link.state === "active"
                ? "success"
                : link.state === "rejected"
                  ? "error"
                  : "default"
            }
          />
          {link.data_types.map((d) => (
            <Chip key={d} label={d} size="small" variant="outlined" />
          ))}
        </Box>
        {link.rejection_reason && (
          <Typography variant="caption" color="error">
            Reason: {link.rejection_reason}
          </Typography>
        )}
      </Box>
      {link.direction === "incoming" && link.state === "pending_incoming" && (
        <>
          <IconButton
            color="primary"
            onClick={() => handleAccept(link)}
            title="Accept"
          >
            <CheckIcon />
          </IconButton>
          <IconButton
            color="error"
            onClick={() => handleReject(link)}
            title="Reject"
          >
            <CloseIcon />
          </IconButton>
        </>
      )}
      {(link.state === "active" ||
        link.state === "rejected" ||
        (link.direction === "outgoing" &&
          link.state === "pending_outgoing")) && (
        <IconButton
          color="error"
          onClick={() => setToDelete(link)}
          title={
            link.state === "active"
              ? "Remove"
              : link.state === "rejected"
                ? "Dismiss"
                : "Cancel proposal"
          }
        >
          {link.state === "active" ? <DeleteIcon /> : <CloseIcon />}
        </IconButton>
      )}
    </Box>
  );

  return (
    <Box sx={{ p: 2 }}>
      <Box sx={{ display: "flex", alignItems: "center", mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>
          Outgoing links (we send to partner groups)
        </Typography>
        <Button endIcon={<AddIcon />} onClick={() => setOpenNew(true)} primary>
          New
        </Button>
      </Box>
      {outgoing.length === 0 ? (
        <Typography color="text.secondary" sx={{ mb: 2 }}>
          No outgoing links yet.
        </Typography>
      ) : (
        outgoing.map(renderLink)
      )}

      <Divider sx={{ my: 2 }} />

      <Typography variant="h6" sx={{ mb: 1 }}>
        Incoming links (partner groups send to us)
      </Typography>
      {incoming.length === 0 ? (
        <Typography color="text.secondary">No incoming links.</Typography>
      ) : (
        incoming.map(renderLink)
      )}

      <Dialog
        open={openNew}
        onClose={() => setOpenNew(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Sync with another group</DialogTitle>
        <DialogContent dividers>
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2, mt: 1 }}>
            <TextField
              label="Peer instance"
              select
              value={form.peer_instance_id}
              onChange={(e) =>
                setForm({
                  ...form,
                  peer_instance_id: Number(e.target.value),
                  partner_group_id: "",
                })
              }
            >
              {(peers || []).map((p) => (
                <MenuItem key={p.id} value={p.id}>
                  {p.name} ({p.url})
                </MenuItem>
              ))}
            </TextField>

            <TextField
              label="Partner group"
              select
              value={form.partner_group_id}
              onChange={(e) =>
                setForm({ ...form, partner_group_id: Number(e.target.value) })
              }
              disabled={typeof form.peer_instance_id !== "number"}
              helperText={
                typeof form.peer_instance_id === "number" && !peerGroups
                  ? "Loading groups from the peer…"
                  : undefined
              }
            >
              {(peerGroups || [])
                .filter((g) => !g.single_user_group)
                .map((g) => (
                  <MenuItem key={g.id} value={g.id}>
                    {g.name} ({g.id})
                  </MenuItem>
                ))}
            </TextField>

            <FormControl fullWidth>
              <InputLabel id="sync-data-types-label">Data types</InputLabel>
              <Select
                labelId="sync-data-types-label"
                label="Data types"
                multiple
                value={form.data_types}
                renderValue={(selected) => (selected as string[]).join(", ")}
                onChange={(e) =>
                  setForm({
                    ...form,
                    data_types: e.target.value as unknown as SyncDataType[],
                  })
                }
              >
                {DATA_TYPES.map((d) => (
                  <MenuItem key={d} value={d}>
                    <Checkbox checked={form.data_types.includes(d)} />
                    <ListItemText primary={d} />
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <TextField
              label="Message (optional)"
              placeholder="I want to share with you my …"
              multiline
              minRows={2}
              value={form.message}
              onChange={(e) => setForm({ ...form, message: e.target.value })}
              helperText="Shown to the partner group admin when they review the proposal."
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenNew(false)}>Cancel</Button>
          <Button primary onClick={handleCreate}>
            Propose
          </Button>
        </DialogActions>
      </Dialog>

      <ConfirmDeletionDialog
        deleteFunction={handleDelete}
        dialogOpen={toDelete !== null}
        closeDialog={() => setToDelete(null)}
        resourceName="sync link"
      />
    </Box>
  );
};

export default GroupSyncLinks;
