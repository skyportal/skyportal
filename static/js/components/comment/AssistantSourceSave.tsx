import { useState } from "react";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";

import { useGetSourceSaveGroupsQuery } from "../../ducks/groups";
import {
  useGetObjGroupsQuery,
  useUpdateSourceGroupsMutation,
} from "../../ducks/source";

const AssistantSourceSave = ({
  objId,
  groupId,
  groupName,
}: {
  objId: string;
  groupId?: number;
  groupName?: string;
}) => {
  const [error, setError] = useState("");
  const { data: groups } = useGetSourceSaveGroupsQuery();
  const {
    data: activeGroups,
    isFetching,
    refetch,
  } = useGetObjGroupsQuery({
    id: objId,
    activeOnly: true,
  });
  const [save, { isLoading }] = useUpdateSourceGroupsMutation();
  const search = groupName?.trim().toLowerCase();
  const matches = (groups ?? []).filter(({ id, name }) =>
    groupId !== undefined
      ? id === groupId
      : !!search && name.toLowerCase().includes(search),
  );
  const group = matches.length === 1 ? matches[0] : undefined;
  if (!group || !activeGroups) return null;

  const saved = activeGroups.some(({ id }) => id === group.id);
  const submit = async () => {
    setError("");
    try {
      await save({
        objId,
        inviteGroupIds: [group.id],
        saveOnly: true,
      }).unwrap();
    } catch {
      setError(
        "Could not save the source. Check your group permissions or refresh the source.",
      );
      return;
    }
    const refreshed = await refetch();
    if (!refreshed.data?.some(({ id }) => id === group.id)) {
      setError(
        "The save was submitted, but active group membership could not be verified.",
      );
    }
  };

  return (
    <Box sx={{ my: 1 }}>
      {saved ? (
        <Typography variant="body2">
          Saved {objId} in {group.name}.
        </Typography>
      ) : (
        <Button
          variant="outlined"
          size="small"
          onClick={submit}
          disabled={isLoading || isFetching}
        >
          Save {objId} to {group.name}
        </Button>
      )}
      {error && !saved && <Alert severity="warning">{error}</Alert>}
    </Box>
  );
};

export default AssistantSourceSave;
