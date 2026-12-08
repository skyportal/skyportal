import { useState } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Button from "../Button";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import TextField from "@mui/material/TextField";
import IconButton from "@mui/material/IconButton";
import DeleteIcon from "@mui/icons-material/Delete";
import EditIcon from "@mui/icons-material/Edit";
import AddIcon from "@mui/icons-material/Add";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetProfileQuery } from "../../ducks/profile";
import {
  useGetPeerInstancesQuery,
  useCreatePeerInstanceMutation,
  useUpdatePeerInstanceMutation,
  useDeletePeerInstanceMutation,
  PeerInstance,
} from "../../ducks/peer_instances";
import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import Spinner from "../Spinner";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";

const PeerInstancesPage = () => {
  const dispatch = useAppDispatch();
  const { data: profile } = useGetProfileQuery();
  const isSysAdmin = profile?.permissions?.includes("System admin");

  const { data: peers, isLoading } = useGetPeerInstancesQuery();
  const [createPeer] = useCreatePeerInstanceMutation();
  const [updatePeer] = useUpdatePeerInstanceMutation();
  const [deletePeer] = useDeletePeerInstanceMutation();

  const [openNew, setOpenNew] = useState(false);
  const [form, setForm] = useState({
    name: "",
    url: "",
    super_admin_token: "",
  });
  const [toEdit, setToEdit] = useState<PeerInstance | null>(null);
  const [editForm, setEditForm] = useState({
    name: "",
    url: "",
    super_admin_token: "",
  });
  const [toDelete, setToDelete] = useState<any>(null);

  if (!profile) return <Spinner />;
  if (!isSysAdmin)
    return (
      <Box sx={{ p: 2 }}>
        <Typography>Only system admins can manage peer instances.</Typography>
      </Box>
    );

  const handleCreate = async () => {
    if (!form.name || !form.url || !form.super_admin_token) {
      dispatch(showNotification("All fields are required.", "error"));
      return;
    }
    const result: any = await createPeer(form);
    if (result?.error) return;
    dispatch(showNotification("Peer plugged."));
    setOpenNew(false);
    setForm({ name: "", url: "", super_admin_token: "" });
  };

  const openEdit = (peer: PeerInstance) => {
    setToEdit(peer);
    setEditForm({ name: peer.name, url: peer.url, super_admin_token: "" });
  };

  const handleEdit = async () => {
    if (!toEdit) return;
    const patch: {
      name?: string;
      url?: string;
      super_admin_token?: string;
    } = {};
    if (editForm.name !== toEdit.name) patch.name = editForm.name;
    if (editForm.url !== toEdit.url) patch.url = editForm.url;
    if (editForm.super_admin_token)
      patch.super_admin_token = editForm.super_admin_token;
    if (Object.keys(patch).length === 0) {
      setToEdit(null);
      return;
    }
    const result: any = await updatePeer({ id: toEdit.id, patch });
    if (result?.error) return;
    dispatch(showNotification("Peer updated."));
    setToEdit(null);
  };

  const handleDelete = async () => {
    if (!toDelete) return;
    const result: any = await deletePeer(toDelete.id);
    if (!result?.error) dispatch(showNotification("Peer removed."));
    setToDelete(null);
  };

  const columns: any[] = [
    { field: "name", headerName: "Name", flex: 1, minWidth: 120 },
    { field: "url", headerName: "URL", flex: 2, minWidth: 200 },
    {
      field: "manage",
      headerName: "",
      width: 120,
      sortable: false,
      filterable: false,
      renderCell: (params: any) => (
        <Box sx={{ display: "flex" }} onClick={(e) => e.stopPropagation()}>
          <IconButton onClick={() => openEdit(params.row)}>
            <EditIcon />
          </IconButton>
          <IconButton color="error" onClick={() => setToDelete(params.row)}>
            <DeleteIcon />
          </IconButton>
        </Box>
      ),
    },
  ];

  const Toolbar = () => (
    <DataGridToolbar title="Peer instances">
      <IconButton onClick={() => setOpenNew(true)} name="new_peer_instance">
        <AddIcon />
      </IconButton>
    </DataGridToolbar>
  );

  return (
    <Box sx={{ p: 2 }}>
      <StyledDataGrid
        rows={peers || []}
        columns={columns}
        getRowId={(r: any) => r.id}
        loading={isLoading}
        pageSizeOptions={[25, 50, 100, { value: -1, label: "All" }]}
        initialState={{
          pagination: { paginationModel: { pageSize: -1 } },
          sorting: { sortModel: [{ field: "name", sort: "asc" }] },
        }}
        slots={{ toolbar: Toolbar }}
        showToolbar
      />

      <Dialog
        open={openNew}
        onClose={() => setOpenNew(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Plug a peer instance</DialogTitle>
        <DialogContent dividers>
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2, mt: 1 }}>
            <TextField
              label="Label"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              helperText="Free-form label shown in the UI; peers are identified by URL."
            />
            <TextField
              label="Base URL"
              value={form.url}
              onChange={(e) => setForm({ ...form, url: e.target.value })}
              placeholder="https://fritz.example"
            />
            <TextField
              label="Super-admin token on the peer"
              value={form.super_admin_token}
              onChange={(e) =>
                setForm({ ...form, super_admin_token: e.target.value })
              }
              helperText="Issued on the peer by a super admin; stored encrypted here."
              type="password"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenNew(false)}>Cancel</Button>
          <Button primary onClick={handleCreate}>
            Plug
          </Button>
        </DialogActions>
      </Dialog>

      <Dialog
        open={toEdit !== null}
        onClose={() => setToEdit(null)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Edit peer instance</DialogTitle>
        <DialogContent dividers>
          <Box sx={{ display: "flex", flexDirection: "column", gap: 2, mt: 1 }}>
            <TextField
              label="Label"
              value={editForm.name}
              onChange={(e) =>
                setEditForm({ ...editForm, name: e.target.value })
              }
            />
            <TextField
              label="Base URL"
              value={editForm.url}
              onChange={(e) =>
                setEditForm({ ...editForm, url: e.target.value })
              }
            />
            <TextField
              label="Super-admin token on the peer"
              value={editForm.super_admin_token}
              onChange={(e) =>
                setEditForm({
                  ...editForm,
                  super_admin_token: e.target.value,
                })
              }
              helperText="Leave blank to keep the stored token."
              type="password"
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setToEdit(null)}>Cancel</Button>
          <Button primary onClick={handleEdit}>
            Save
          </Button>
        </DialogActions>
      </Dialog>

      <ConfirmDeletionDialog
        deleteFunction={handleDelete}
        dialogOpen={toDelete !== null}
        closeDialog={() => setToDelete(null)}
        resourceName={`peer ${toDelete?.name ?? ""}`}
      />
    </Box>
  );
};

export default PeerInstancesPage;
