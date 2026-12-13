import { useState } from "react";

import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useUpdateGroupMutation } from "../../ducks/groups";
import Button from "../Button";

const initialForm = (group: any) => ({
  name: group.name ?? "",
  nickname: group.nickname ?? "",
  description: group.description ?? "",
  private: group.private ?? false,
  auto_accept_requests: group.auto_accept_requests ?? false,
  discoverable_data: group.discoverable_data ?? true,
});

const TEXT_FIELDS = [
  { field: "name", label: "Group Name" },
  { field: "nickname", label: "Nickname" },
  { field: "description", label: "Description" },
] as const;

const CHECKBOXES = [
  {
    field: "private",
    label: "Private (invisible to non-members)",
    testId: undefined,
  },
  {
    field: "auto_accept_requests",
    label: "Automatically accept requests to join this group",
    testId: "editAutoAcceptRequestsCheckbox",
  },
  {
    field: "discoverable_data",
    label: "Let non-members see that this group's data exists, and ask for it",
    testId: "editDiscoverableDataCheckbox",
  },
] as const;

const GroupSettingsForm = ({ group }: { group: any }) => {
  const dispatch = useAppDispatch();
  const [updateGroup, { isLoading }] = useUpdateGroupMutation();
  const [form, setForm] = useState(() => initialForm(group));
  const changed = JSON.stringify(form) !== JSON.stringify(initialForm(group));

  const handleSubmit = async () => {
    const { error } = await updateGroup({
      group_id: group.id,
      form_data: {
        ...form,
        // empty optional fields -> null (avoids a "" clash on the unique nickname)
        nickname: form.nickname || null,
        description: form.description || null,
      },
    });
    if (!error) dispatch(showNotification("Group updated"));
  };

  return (
    <Paper
      variant="outlined"
      sx={{ p: 2, display: "flex", flexDirection: "column", gap: 2 }}
    >
      {TEXT_FIELDS.map(({ field, label }) => (
        <TextField
          key={field}
          label={label}
          value={form[field]}
          onChange={(e) => setForm({ ...form, [field]: e.target.value })}
        />
      ))}
      <Box sx={{ display: "flex", flexDirection: "column" }}>
        {CHECKBOXES.map(({ field, label, testId }) => (
          <FormControlLabel
            key={field}
            control={
              <Checkbox
                checked={form[field]}
                onChange={(e) =>
                  setForm({ ...form, [field]: e.target.checked })
                }
                data-testid={testId}
              />
            }
            label={label}
          />
        ))}
      </Box>
      <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
        <Button
          primary
          onClick={handleSubmit}
          disabled={!changed || isLoading}
          data-testid="submitEditGroupButton"
        >
          Save
        </Button>
      </Box>
    </Paper>
  );
};

export default GroupSettingsForm;
