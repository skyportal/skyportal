import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";

import {
  useGetBrokersQuery,
  usePostBrokerFilterVersionMutation,
} from "../../ducks/brokers";
import { useAddGroupFilterMutation } from "../../ducks/filter";
import { useGetGroupQuery } from "../../ducks/group";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useAppDispatch } from "../../types/hooks";
import SearchableValueSelect from "../SearchableValueSelect";

interface NewFilterDialogProps {
  open: boolean;
  onClose: () => void;
  brokerId?: number;
  groupId?: number;
  streamIds?: number[];
  version?: { altdata: any[]; filters?: any };
}

const NewFilterDialog = ({
  open,
  onClose,
  brokerId,
  groupId,
  streamIds,
  version,
}: NewFilterDialogProps) => {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const [addGroupFilter] = useAddGroupFilterMutation();
  const [postVersion] = usePostBrokerFilterVersionMutation();
  const { data: groups } = useGetGroupsQuery();
  const { data: brokers = [] } = useGetBrokersQuery();

  const [name, setName] = useState("");
  const [selectedGroup, setSelectedGroup] = useState<number | "">("");
  const [selectedStream, setSelectedStream] = useState<number | "">("");
  const [selectedBroker, setSelectedBroker] = useState<number | "">("");
  const group = groupId ?? selectedGroup;
  const lockedStream = streamIds?.length === 1 ? streamIds[0] : undefined;
  const stream = lockedStream ?? selectedStream;
  const broker = brokerId ?? selectedBroker;
  const { currentData: groupData } = useGetGroupQuery(group, {
    skip: group === "",
  });
  const groupStreams = (groupData?.streams ?? []).filter(
    (s: any) => !streamIds || streamIds.includes(s.id),
  );
  const filterBrokers = brokers.filter(
    (b) => b.id === brokerId || (b.active && b.filter_kind !== "none"),
  );
  const incomplete =
    !name ||
    group === "" ||
    stream === "" ||
    (filterBrokers.length > 0 && broker === "");

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    const { data } = await addGroupFilter({
      name,
      group_id: group,
      stream_id: stream,
      broker_id: broker || null,
    });
    if (!data) return;
    if (version && broker !== "") {
      const saved = await postVersion({
        brokerId: broker,
        filterId: data.id,
        ...version,
      });
      if ("error" in saved) {
        dispatch(
          showNotification("Filter created without its pipeline.", "error"),
        );
      }
    }
    navigate(`/filter/${data.id}`);
  };

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <form onSubmit={onCreate}>
        <DialogTitle>New filter</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <TextField
              autoFocus
              size="small"
              label="Name"
              name="filter_name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <SearchableValueSelect
              size="small"
              label="Group"
              options={groups?.userAccessible || []}
              value={group === "" ? null : group}
              disabled={groupId !== undefined}
              onChange={(id: number | null) => {
                setSelectedGroup(id ?? "");
                setSelectedStream("");
              }}
            />
            {groupData && !groupStreams.length ? (
              <Typography variant="body2" color="text.secondary">
                This group has no stream, so it cannot have a filter yet. Add
                one on the{" "}
                <Link to={`/group/${group}?tab=filters`} onClick={onClose}>
                  group page
                </Link>{" "}
                first.
              </Typography>
            ) : (
              <SearchableValueSelect
                size="small"
                label="Stream"
                options={groupStreams}
                value={stream === "" ? null : stream}
                disabled={lockedStream !== undefined || group === ""}
                onChange={(id: number | null) => setSelectedStream(id ?? "")}
              />
            )}
            {filterBrokers.length > 0 && (
              <TextField
                select
                size="small"
                label="Broker"
                value={broker}
                disabled={brokerId !== undefined}
                onChange={(e) => setSelectedBroker(Number(e.target.value))}
              >
                {filterBrokers.map((b) => (
                  <MenuItem key={b.id} value={b.id}>
                    {b.name}
                  </MenuItem>
                ))}
              </TextField>
            )}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            type="submit"
            variant="contained"
            disabled={incomplete}
            data-testid="add-filter-dialog-submit"
          >
            Create filter
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
};

export default NewFilterDialog;
