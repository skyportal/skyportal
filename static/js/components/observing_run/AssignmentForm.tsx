import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import { Controller, useForm, useWatch } from "react-hook-form";
import Select from "@mui/material/Select";
import InputLabel from "@mui/material/InputLabel";
import TextField from "@mui/material/TextField";
import FormControl from "@mui/material/FormControl";
import MenuItem from "@mui/material/MenuItem";
import Box from "@mui/material/Box";
import MuiLink from "@mui/material/Link";
import { Link } from "react-router-dom";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import { useSubmitAssignmentMutation } from "../../ducks/source";

import Button from "../Button";
import { observingRunTitle } from "./ObservingRunTitle";
import { MatchingSourceWarning } from "../source/AssociatedObjs";
import AwaitingWarning from "../classification_queue/AwaitingWarning";
import { useGetInstrumentsQuery } from "../../ducks/instruments";

dayjs.extend(utc);

export const ASSIGNMENT_PURPOSES = [
  { value: "classification", label: "Classification" },
  { value: "follow-up", label: "Follow-up" },
];

interface AssignmentFormProps {
  obj_id: string;
  observingRunList: any[];
  associatedAssignments?: any[];
  awaiting?: { key: string; text: string }[];
}

const AssignmentForm = ({
  obj_id,
  observingRunList,
  associatedAssignments = [],
  awaiting,
}: AssignmentFormProps) => {
  const [submitAssignment] = useSubmitAssignmentMutation();

  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const groups = useGetGroupsQuery().data?.all ?? [];

  const { handleSubmit, getValues, reset, register, control } = useForm();
  const watchedRunId = useWatch({ control, name: "run_id" });

  // the use of integer dates leads to some upcoming runs being
  // left out depending on the timezone
  const upcomingObservingRuns = observingRunList.filter((run: any) =>
    dayjs().isBefore(dayjs(run.run_end_utc).add(2, "day")),
  );

  if (upcomingObservingRuns.length === 0) {
    return (
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 2,
          px: 2,
          py: 1.5,
          border: 1,
          borderStyle: "dashed",
          borderColor: "divider",
          borderRadius: 1,
          color: "text.secondary",
          fontSize: "0.875rem",
        }}
      >
        No upcoming observing run to assign this source to.
        <MuiLink
          component={Link}
          to="/runs"
          underline="none"
          sx={{ fontWeight: 600, whiteSpace: "nowrap" }}
        >
          Observing runs
        </MuiLink>
      </Box>
    );
  }

  const initialFormState = {
    comment: "",
    run_id:
      upcomingObservingRuns.length > 0 ? upcomingObservingRuns[0].id : null,
    priority: "1",
    purpose: "",
    obj_id,
  };

  const onSubmit = () => {
    const formData = {
      // Need to add obj_id, etc to form data for request
      ...initialFormState,
      ...getValues(),
    };
    submitAssignment({ ...formData, purpose: formData.purpose || null });
    reset(initialFormState);
  };

  const runId = watchedRunId ?? initialFormState.run_id;

  return (
    <form onSubmit={handleSubmit(onSubmit)}>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: {
            xs: "1fr",
            md: "minmax(0, 3fr) 7rem 10rem minmax(0, 2fr) auto",
          },
          gap: 1.5,
          alignItems: "center",
          pt: 1,
        }}
      >
        <FormControl size="small" fullWidth>
          <InputLabel id="assignmentSelect">Choose Run</InputLabel>
          <Controller
            {...({
              inputProps: { MenuProps: { disableScrollLock: true } },
              "data-testid": "assignmentSelect",
            } as any)}
            name="run_id"
            control={control}
            rules={{ required: true }}
            defaultValue={
              upcomingObservingRuns.length > 0
                ? upcomingObservingRuns[0].id
                : null
            }
            render={({ field: { onChange, value } }) => (
              <Select
                labelId="assignmentSelect"
                label="Choose Run"
                onChange={onChange}
                value={value}
                size="small"
              >
                {upcomingObservingRuns?.map((observingRun: any) => (
                  <MenuItem
                    value={observingRun.id}
                    key={observingRun.id.toString()}
                    sx={{ whiteSpace: "break-spaces" }}
                  >
                    {observingRunTitle(
                      observingRun,
                      instrumentList,
                      telescopeList,
                      groups,
                    )}
                  </MenuItem>
                ))}
              </Select>
            )}
          />
        </FormControl>
        <FormControl size="small" fullWidth>
          <InputLabel id="prioritySelect">Priority</InputLabel>
          <Controller
            {...({
              inputProps: { MenuProps: { disableScrollLock: true } },
            } as any)}
            defaultValue="1"
            name="priority"
            control={control}
            rules={{ required: true }}
            render={({ field: { onChange, value } }) => (
              <Select
                labelId="prioritySelect"
                label="Priority"
                onChange={onChange}
                value={value}
                size="small"
              >
                {["1", "2", "3", "4", "5"].map((prio) => (
                  <MenuItem value={prio} key={prio}>
                    {prio}
                  </MenuItem>
                ))}
              </Select>
            )}
          />
        </FormControl>
        <FormControl size="small" fullWidth>
          <InputLabel id="purposeSelect">Purpose</InputLabel>
          <Controller
            {...({
              inputProps: { MenuProps: { disableScrollLock: true } },
            } as any)}
            defaultValue=""
            name="purpose"
            control={control}
            render={({ field: { onChange, value } }) => (
              <Select
                labelId="purposeSelect"
                label="Purpose"
                onChange={onChange}
                value={value}
                size="small"
                data-testid="assignmentPurposeSelect"
              >
                <MenuItem value="">None</MenuItem>
                {ASSIGNMENT_PURPOSES.map(({ value: purpose, label }) => (
                  <MenuItem value={purpose} key={purpose}>
                    {label}
                  </MenuItem>
                ))}
              </Select>
            )}
          />
        </FormControl>
        <TextField
          {...register("comment")}
          id="standard-textarea"
          label="Comment"
          variant="outlined"
          multiline
          defaultValue=""
          name="comment"
          data-testid="assignmentCommentInput"
          size="small"
          fullWidth
        />
        <Button
          primary
          type="submit"
          name="assignmentSubmitButton"
          data-testid="assignmentSubmitButton"
        >
          Submit
        </Button>
      </Box>
      <Box sx={{ pt: 1.5, "&:empty": { display: "none" } }}>
        <MatchingSourceWarning
          matches={associatedAssignments
            .filter((assignment) => assignment.run_id === runId)
            .map((assignment) => ({
              ...assignment,
              text: `is already assigned to this run (${assignment.status}${
                assignment.requester
                  ? `, by ${assignment.requester.username}`
                  : ""
              }).`,
            }))}
        />
        <AwaitingWarning items={awaiting} />
      </Box>
    </form>
  );
};

export default AssignmentForm;
