import { useState } from "react";

import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";

import { useGetGroupsQuery } from "../../ducks/groups";
import {
  useGetSourceQuery,
  useUpdateSourceGroupsMutation,
} from "../../ducks/source";

const isSaved = (source: unknown, groupId: number) =>
  (
    source as { groups?: { id: number; active?: boolean }[] } | undefined
  )?.groups?.some(
    (membership) => membership.id === groupId && membership.active,
  );

const AssistantSourceSave = ({
  objId,
  groupId,
}: {
  objId: string;
  groupId: number;
}) => {
  const [error, setError] = useState("");
  const { data: groups } = useGetGroupsQuery();
  const { data: source, isFetching, refetch } = useGetSourceQuery(objId);
  const [save, { isLoading }] = useUpdateSourceGroupsMutation();
  const group = groups?.userAccessible.find(({ id }) => id === groupId);
  if (!group || !source) return null;

  const saved = isSaved(source, groupId);
  const submit = async () => {
    setError("");
    try {
      await save({ objId, inviteGroupIds: [groupId], saveOnly: true }).unwrap();
    } catch {
      setError(
        "Could not save the source. Check your group permissions or refresh the source.",
      );
      return;
    }
    const refreshed = await refetch();
    if (!isSaved(refreshed.data, groupId)) {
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
